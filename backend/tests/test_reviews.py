import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx
from docx import Document
from fastapi.testclient import TestClient

from prepbit.api import create_app
from prepbit.providers import Providers, ProviderError
from prepbit.reviews import local_finding, local_review, validate
from prepbit.settings import load_settings
from prepbit.store import Store
from prepbit.worker import process
from test_foundation import make_profile

API = "/api/v1"
LINE = "I maintained weekly clinic schedules in order to keep shifts up to date."
SOURCE = "Experience\nClinic scheduler\n" + LINE + "\ncontact@example.org"
EXAMPLE = Path(__file__).resolve().parents[1] / "files/prompts/ats-review-v1.md"


def headers():
    return {"Idempotency-Key": uuid4().hex}


class Reviews(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        profile = make_profile(Path(tmp), "sprint-three", 14028)
        self.enterContext(patch.dict(os.environ, {"PREPBIT_SETTINGS_FILE": str(profile)}))
        self.setup_mode(True)

    def setup_mode(self, local):
        self.cfg = load_settings(local_only=local)
        self.store = Store(self.cfg)
        self.api = self.enterContext(TestClient(create_app(self.cfg), base_url=self.cfg.server.listen_origin))
        self.api.post(API + "/workspaces")
        self.chat = []
        self.fabricate = False

    def mock_http(self, request):
        body = json.loads(request.content)
        schema = body["response_format"]["json_schema"]
        user = json.loads(body["messages"][1]["content"])
        self.chat.append((schema["name"], user))
        if schema["name"] == "resume_scan":
            self.assertEqual(schema["schema"]["required"], list(user["passages"]))
            self.assertFalse(schema["schema"]["additionalProperties"])
            result = {key: "experience" if key == "b3" else "skip" for key in user["passages"]}
        elif schema["name"] == "resume_roast":
            self.assertIn("B3", schema["schema"]["$defs"]["Finding"]["properties"]["block_id"]["enum"])
            result = {"findings":[{"block_id":"B3","mild":"The purpose clause could be shorter.",
                    "spicy":"This phrase took a detour.","scorched":"Your schedule has a shift for excess words.",
                    "fix":"Shorten the phrase to ‘to’.","heat":2}]}
        elif schema["name"] == "resume_edits":
            self.assertEqual(schema["schema"]["required"], list(user))
            result = {key: {"after": text.replace("in order to", "to") + (" Saved 40%." if self.fabricate else ""),
                            "reason": "Shortens the purpose clause."} for key, text in user.items()}
        else:
            self.assertEqual(schema["name"], "ats_review")
            self.assertEqual(schema["schema"]["properties"]["edits"]["maxItems"], 0)
            self.assertNotIn("uniqueItems", json.dumps(schema["schema"]))
            criteria = schema["schema"]["properties"]["criteria"]["properties"]
            self.assertEqual(criteria["parseability"]["properties"]["rating"]["type"], "null")
            self.assertEqual(criteria["clarity"]["properties"]["rating"]["type"], "integer")
            self.assertIn("Treat resume text", body["messages"][0]["content"])
            fence = chr(96)*3
            result = json.loads(EXAMPLE.read_text(encoding="utf-8").split("## Example model response")[1]
                                .split(fence+"json")[1].split(fence)[0])
        return httpx.Response(200,json={"choices":[{"message":{"content":json.dumps(result)}}]})

    def run_ticket(self, ticket):
        job = self.store.claim()
        self.assertEqual(job.id, ticket["job_id"])
        def factory(settings):
            self.assertFalse(settings.local_only, "Local mode opened a provider")
            return Providers(settings, httpx.MockTransport(self.mock_http))
        process(self.store, job, factory)
        return self.api.get(API+"/jobs/"+job.id).json()

    def upload(self, file=None):
        if file:
            body = {"files":{"file": file}}
        else:
            body = {"json":{"text": SOURCE}}
        ticket = self.api.post(API+"/resumes", **body, headers=headers()).json()
        self.assertEqual(self.run_ticket(ticket)["state"], "succeeded")
        return ticket["resource_id"]

    def review(self, rid, **opts):
        created = self.api.post(f"{API}/resumes/{rid}/reviews", json=opts, headers=headers())
        self.assertEqual(created.status_code, 202, created.text)
        ticket = created.json()
        if ticket["state"] != "succeeded":
            self.run_ticket(ticket)
        return self.api.get(API+"/reviews/"+ticket["resource_id"]).json()

    def test_apply_only_accepted_blocks_and_score_actual_child(self):
        parent = self.upload()
        review = self.review(parent, kind="improve")
        self.assertEqual(review["result"]["score"], 67)
        edit = review["result"]["edits"][0]
        self.assertEqual((edit["before"],edit["block_id"]), (LINE,"b3"))
        url = API+"/reviews/"+review["id"]
        decision = {"block_id":"b3","before":LINE,"status":"skipped","expected_revision":0}
        self.assertEqual(self.api.patch(url+"/decisions",json=decision).json()["revision"], 1)
        self.assertEqual(self.api.patch(url+"/decisions",json=decision).status_code, 409)
        decision.update(expected_revision=1,status="undo")
        self.assertEqual(self.api.patch(url+"/decisions",json=decision).status_code, 200)
        decision.update(expected_revision=2,status="accepted",text="Maintained weekly clinic schedules to keep shifts up to date.")
        self.assertEqual(self.api.patch(url+"/decisions",json={**decision,"before":"wrong"}).status_code,409)
        self.assertEqual(self.api.patch(url+"/decisions",json=decision).status_code,200)
        original = self.api.get(f"{API}/resumes/{parent}/export").text
        preview = original.replace(LINE, decision["text"])
        self.assertEqual(self.api.get(url).json()["preview"], preview)
        key = headers()
        ticket = self.api.post(url+"/apply",json={"expected_revision":3},headers=key).json()
        self.assertEqual(ticket,self.api.post(url+"/apply",json={"expected_revision":3},headers=key).json())
        child = ticket["resource_id"]
        self.assertEqual(self.run_ticket(ticket)["state"],"succeeded")
        self.assertEqual(self.api.get(f"{API}/resumes/{child}").json()["parent_id"],parent)
        self.assertEqual(self.api.get(f"{API}/resumes/{child}/export").text,preview)
        self.assertEqual(self.api.get(f"{API}/resumes/{parent}/export").text,original)
        score = self.review(child,kind="improve",mode="score_only")["result"]
        self.assertEqual(score["edits"],[])
        self.assertGreater(score["score"],67)
        self.assertEqual(self.review(parent,kind="improve")["decisions"]["b3"]["text"],decision["text"])

    def test_workspace_isolation_and_job_description(self):
        doc = Document()
        for line in SOURCE.splitlines():
            doc.add_paragraph(line)
        buf = io.BytesIO()
        doc.save(buf)
        rid = self.upload(("source.docx",buf.getvalue()))
        plain = self.review(rid,kind="improve",target_role="Office coordinator")
        targeted = self.review(rid,kind="improve",job_description="Maintain weekly clinic schedules.")
        self.assertIsNone(plain["result"]["criteria"]["job_alignment"]["rating"])
        self.assertIsNotNone(targeted["result"]["criteria"]["parseability"]["rating"])
        self.assertEqual(targeted["result"]["criteria"]["job_alignment"]["rating"],2)
        self.assertIn("J1",targeted["result"]["criteria"]["job_alignment"]["basis_ids"])
        other = self.enterContext(TestClient(create_app(self.cfg),base_url=self.cfg.server.listen_origin))
        other.post(API+"/workspaces")
        for path in ("/reviews/"+plain["id"],"/resumes/"+rid+"/export"):
            self.assertEqual(other.get(API+path).status_code,404)
        self.assertEqual(other.post(f"{API}/resumes/{rid}/reviews",json={"kind":"roast"},headers=headers()).status_code,404)

    def test_hosted_contract_and_invalid_metric(self):
        self.setup_mode(False)
        rid = self.upload()
        roast = self.review(rid,kind="roast")
        finding = roast["result"]["findings"][0]
        self.assertEqual((finding["block_id"], finding["quote"]), ("b3", LINE))
        self.assertEqual(len(set(finding["tones"])), 3)
        self.assertEqual(self.review(rid,kind="roast")["id"],roast["id"])
        self.assertEqual(sum(name=="resume_roast" for name,_ in self.chat),1)
        self.assertEqual(self.review(rid,kind="improve")["result"]["score"],67)
        self.assertEqual([name for name, _ in self.chat[-2:]], ["ats_review", "resume_edits"])
        self.assertEqual(self.chat[-1][1]["B3"], LINE)
        self.fabricate=True
        failed = self.review(rid,kind="improve",target_role="Office coordinator")
        self.assertEqual((failed["state"],failed["error"]),("failed","unsupported_replacement"))
        self.assertNotIn("contact@example.org",json.dumps(self.chat))

    def test_duplicate_evidence_rejected_in_application(self):
        row = {"id":"B1","text":LINE,"heading":False,"editable":True}
        payload = {"blocks":[row],"parser_observations":[],"job_requirements":[],"mode":"review"}
        result = local_review("improve",payload)
        validate(result,"improve",payload)
        result["edits"][0]["basis_ids"].append("B1")
        with self.assertRaisesRegex(ProviderError,"invalid_replacement"):
            validate(result,"improve",payload)
        result["criteria"]["clarity"]["basis_ids"] = ["B1","B1"]
        with self.assertRaisesRegex(ProviderError,"invalid_rubric_evidence"):
            validate(result,"improve",payload)

    def test_bad_ids_stale_text_and_unready_version(self):
        rid = self.upload()
        review = self.review(rid,kind="improve")
        url = API+"/reviews/"+review["id"]+"/decisions"
        for block,before in (("foreign",LINE),("b3","different original")):
            self.assertEqual(self.api.patch(url,json={"expected_revision":0,"block_id":block,
                "before":before,"status":"accepted","text":"My edit"}).status_code,409)
        pending = self.api.post(API+"/resumes",json={"text":"Second resume with readable text."},headers=headers()).json()
        self.assertEqual(self.api.post(f"{API}/resumes/{pending['resource_id']}/reviews",json={"kind":"roast"},headers=headers()).status_code,409)

    def test_twenty_local_critique_examples(self):
        examples = [
            ("experience","Led intake in order to shorten clinic queues.","phrase"),
            ("project","Used the prototype on a daily basis.","phrase"),
            ("experience","Distributed reports with the use of a shared template.","phrase"),
            ("experience","Helped to prepare monthly financial statements.","phrase"),
            ("project","Utilized Python to group repeated transactions.","phrase"),
            ("skill","Python, SQL, spreadsheet models and dashboards","skills"),
            ("skill","Adobe Illustrator, Figma and accessible UI design","skills"),
            ("skill","Research interviews and prototype testing","skills"),
            ("education","Bachelor of Science in Nursing, 2022","academic"),
            ("education","Certificate in construction project management","academic"),
            ("experience","Reduced packing time by 15% across the warehouse.","measurable"),
            ("project","Improved page load speed by 40%.","measurable"),
            ("experience","Prevented 12 duplicate shipments through reconciliation.","measurable"),
            ("experience","Responsible for maintaining chemistry lab equipment.","contribution"),
            ("project","Worked on a reporting pipeline for the sales team.","contribution"),
            ("experience","Helped coordinate the museum volunteer rota.","contribution"),
            ("experience","Coached 12 students preparing for exams.","scale"),
            ("project","Conducted interviews with 9 commuters.","scale"),
            ("project","Built a miniature compiler for an elective.","example"),
            ("experience","Coordinated the monthly community garden workshop.","example")]
        for section,line,expected in examples:
            with self.subTest(line=line):
                f = local_finding({"text":line,"section":section,"id":"B1"})
                self.assertEqual(f["quote"],line)
                self.assertIn(expected,f["issue"].lower())
                self.assertEqual(len(set(f["tones"])),3)
                self.assertTrue(f["fix"])
