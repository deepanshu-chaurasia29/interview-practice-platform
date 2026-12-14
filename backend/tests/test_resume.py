import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from docx import Document
from fastapi.testclient import TestClient
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from prepbit.api import create_app
from prepbit.ingest import MAX_UPLOAD
from prepbit.providers import ProviderError
from prepbit.scan import Checkpoints, Evidence
from prepbit.settings import load_settings
from prepbit.smoke import FIXTURE
from prepbit.store import Store
from prepbit.worker import process
from test_foundation import make_profile

ROOT = "/api/v1"
LINE = "Designed and tested a new onboarding workflow for twelve customers."


def make_pdf(pages, locked=False):
    writer = PdfWriter()
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica")})
    fonts = DictionaryObject({NameObject("/F1"): writer._add_object(font)})
    for text in pages:
        if text is None:
            writer.add_page(PdfReader(FIXTURE).pages[0])
            continue
        page = writer.add_blank_page(width=612, height=792)
        page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): fonts})
        stream = DecodedStreamObject()
        stream.set_data(("BT /F1 12 Tf 10 300 Td (" + text + ") Tj ET").encode("ascii"))
        page[NameObject("/Contents")] = writer._add_object(stream)
    if locked:
        writer.encrypt("fixture-password")
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


class HostedDouble:
    def __init__(self):
        self.uploads = []
        self.chats = []
        self.fail_pages = set()
        self.invalid = False

    def submit_scan(self, data, key):
        self.uploads.append((data, key))
        return key

    def scan_result(self, remote):
        if remote.rsplit("-", 1)[-1] in self.fail_pages:
            raise ProviderError("incomplete_ocr")
        return {"documents": [{"pages": [{"page_num": 1, "blocks": [
            {"text": "Reduced waiting time for customers.", "reading_order": 2},
            {"text": "Built the first scheduling tool.", "reading_order": 1}]}]}]}

    def structured_chat(self, name, model, instruction, payload, *, schema):
        self.chats.append(payload)
        batch = json.loads(payload)
        labels = {key: batch["section"] for key in batch["passages"]}
        if self.invalid:
            labels["foreign"] = "skill"
        return Evidence(labels)

    def close(self):
        pass


class ResumePipeline(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        path = make_profile(Path(self.temp.name), "fixture", 14004)
        env = patch.dict(os.environ, {"PREPBIT_SETTINGS_FILE": str(path)})
        env.start()
        self.addCleanup(env.stop)
        self.cfg = load_settings(local_only=True)
        self.store = Store(self.cfg)
        self.api = self.client(self.cfg)
        self.fake = HostedDouble()

    def client(self, settings):
        api = self.enterContext(TestClient(create_app(settings), base_url=settings.server.listen_origin))
        self.assertEqual(api.post(ROOT + "/workspaces").status_code, 200)
        return api

    def hosted(self):
        self.cfg = load_settings()
        self.store = Store(self.cfg)
        self.api = self.client(self.cfg)

    def upload(self, *, filename=None, data=None, text=None, parent=None, key=None):
        url = ROOT + ("/resumes/" + parent + "/corrections" if parent else "/resumes")
        body = {"files": {"file": (filename, data)}} if filename else {"json": {"text": text or LINE}}
        return self.api.post(url, **body, headers={"Idempotency-Key": key or uuid4().hex})

    def run_job(self, response):
        self.assertEqual(response.status_code, 202, response.text)
        ticket = response.json()
        job = self.store.claim()
        self.assertEqual(job.id, ticket["job_id"])
        factory = lambda _: self.fail("local scan created a provider client") if self.cfg.local_only else self.fake
        process(self.store, job, factory)
        return self.api.get(ROOT + "/resumes/" + ticket["resource_id"]).json()

    def test_paste_workspace_idempotence_and_cleanup(self):
        token = self.api.cookies.get("prepbit_workspace")
        self.api.post(ROOT + "/workspaces")
        self.assertEqual(token, self.api.cookies.get("prepbit_workspace"))
        accepted = self.upload(key="repeat")
        ticket = accepted.json()
        self.assertEqual(self.upload(key="repeat").json(), ticket)
        self.assertEqual(self.upload(key="repeat", text="Different content").status_code, 409)
        scan = self.run_job(accepted)
        self.assertEqual((scan["mode"], scan["state"]), ("local", "ready"))
        self.assertEqual(scan["profile"][0]["exact_quote"], LINE)
        self.assertEqual(scan["blocks"][0]["id"], scan["profile"][0]["block_id"])
        with self.store.transaction() as db:
            self.assertIsNone(db.execute("SELECT source FROM resumes").fetchone()[0])
        stranger = self.client(self.cfg)
        self.assertEqual(stranger.get(ROOT + "/resumes/" + scan["id"]).status_code, 404)
        self.assertEqual(stranger.get(ROOT + "/jobs/" + ticket["job_id"]).status_code, 404)
        self.assertEqual(stranger.post(ROOT + "/resumes/" + scan["id"] + "/corrections",
            headers={"Idempotency-Key": "new"}, json={"text": LINE}).status_code, 404)
        self.assertEqual(self.api.post(ROOT + "/workspaces", headers={"Origin": "https://unrelated.invalid"}).status_code, 403)
        self.assertEqual(self.api.post(ROOT + "/resumes", headers={"X-Scan-Mode": "sarvam"}).status_code, 409)

    def test_file_validation_and_locked_pdf(self):
        for filename, data, code in [("empty.txt", b"", 422), ("wrong.pdf", b"not a PDF", 415),
                                     ("big.txt", b"x" * (MAX_UPLOAD + 1), 413),
                                     ("legacy.doc", b"binary", 415), ("wrong.txt", b"PK\x03\x04 binary", 415)]:
            self.assertEqual(self.upload(filename=filename, data=data).status_code, code)
        scan = self.run_job(self.upload(filename="locked.pdf", data=make_pdf([LINE], locked=True)))
        self.assertEqual(scan["state"], "needs_text")
        self.assertIn("locked", scan["message"])

    def test_docx_table_and_txt(self):
        doc = Document()
        doc.add_paragraph("Projects")
        doc.add_table(rows=1, cols=1).cell(0, 0).text = LINE
        doc.add_paragraph("Wrote the technical design and shipped the first version.")
        buf = io.BytesIO()
        doc.save(buf)
        scan = self.run_job(self.upload(filename="resume.docx", data=buf.getvalue()))
        self.assertEqual(scan["state"], "ready")
        self.assertEqual(scan["blocks"][1]["text"], LINE)
        self.assertIn("Table 2, row 1", scan["blocks"][1]["location"])
        self.assertEqual(scan["profile"][0]["kind"], "project")
        txt = self.run_job(self.upload(filename="example.TXT", data=("\ufeffSkills\n" + LINE).encode()))
        self.assertEqual(txt["blocks"][1]["location"], "Line 2")

    def test_long_native_pdf_and_chunked_chat(self):
        self.hosted()
        pages = [(f"Project {n} delivered. " + LINE + " ") * 5 for n in range(1, 27)]
        scan = self.run_job(self.upload(filename="projects.pdf", data=make_pdf(pages)))
        self.assertEqual(scan["state"], "ready")
        self.assertFalse(self.fake.uploads)
        self.assertGreater(len(self.fake.chats), 1)
        self.assertEqual(scan["blocks"][-1]["page"], 26)
        self.assertIn("Project 26", scan["profile"][-1]["exact_quote"])

    def test_local_image_only_and_immutable_correction(self):
        original = self.run_job(self.upload(filename="scan.pdf", data=FIXTURE.read_bytes()))
        self.assertEqual(original["missing_pages"], [1])
        self.assertEqual(original["state"], "needs_text")
        child = self.run_job(self.upload(text=LINE, parent=original["id"]))
        self.assertEqual(child["state"], "ready")
        self.assertEqual(child["parent_id"], original["id"])
        self.assertEqual(self.api.get(ROOT + "/resumes/" + original["id"]).json(), original)

    def test_mixed_and_partial_ocr(self):
        self.hosted()
        pdf = make_pdf([LINE, None, None])
        self.fake.fail_pages.add("3")
        scan = self.run_job(self.upload(filename="mixed.pdf", data=pdf))
        self.assertEqual(len(self.fake.uploads), 2)
        self.assertTrue(all(len(PdfReader(io.BytesIO(data)).pages) == 1 for data, _ in self.fake.uploads))
        self.assertEqual(scan["missing_pages"], [3])
        self.assertIn("pages 3", scan["message"])
        self.assertFalse(self.fake.chats)
        self.assertEqual([(b["page"], b["text"]) for b in scan["blocks"]][:2],
                         [(1, LINE), (2, "Built the first scheduling tool.")])
        self.fake.fail_pages.clear()
        scan = self.run_job(self.upload(filename="mixed.pdf", data=pdf))
        self.assertEqual(scan["state"], "ready")
        self.assertEqual(scan["blocks"][-1]["page"], 3)

    def test_masked_evidence_and_rejected_fabrication(self):
        self.hosted()
        scan = self.run_job(self.upload(text=LINE + "\nBuilt reporting tools. alex@example.com +1 415-555-1234 https://example.org/me"))
        self.assertEqual(scan["state"], "ready")
        for private in ("alex@example.com", "555-1234", "example.org"):
            self.assertNotIn(private, str(self.fake.chats))
            self.assertNotIn(private, str(scan["profile"]))
            self.assertIn(private, scan["blocks"][-1]["text"])
        self.assertEqual(scan["profile"][-1]["exact_quote"], "Built reporting tools.")
        self.fake.invalid = True
        scan = self.run_job(self.upload(text=LINE))
        self.assertEqual((scan["state"], scan["error"]), ("failed", "unverified_resume_evidence"))
        self.assertNotIn("fabricated", str(scan))

    def test_restart_resumes_ocr_using_recorded_handle(self):
        self.hosted()
        response = self.upload(filename="scan.pdf", data=FIXTURE.read_bytes()).json()
        first = self.store.claim()
        Checkpoints(self.store, first).step("ocr-1", "already-submitted-1")
        with self.store.transaction(write=True) as db:
            db.execute("UPDATE jobs SET expires=0 WHERE id=?", (first.id,))
        second = self.store.claim()
        with self.assertRaisesRegex(ProviderError, "lease_lost"):
            Checkpoints(self.store, first).step("ocr-1", "stale-write")
        process(self.store, second, lambda _: self.fake)
        scan = self.api.get(ROOT + "/resumes/" + response["resource_id"]).json()
        self.assertEqual(scan["state"], "ready")
        self.assertFalse(self.fake.uploads)
