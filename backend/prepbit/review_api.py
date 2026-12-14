"""Workspace-owned review jobs, optimistic edit decisions and immutable draft exports."""
import hashlib
import json
import re
import time
from pathlib import PurePath
from typing import Literal
from urllib.parse import quote
from uuid import uuid4

from fastapi import Request
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import Field

from .ingest import MAX_TEXT
from .resume_api import ApiError, queue_scan
from .reviews import Strict, assembly


class Options(Strict):
    kind: Literal["roast", "improve"]
    mode: Literal["review", "score_only"] = "review"
    target_role: str = Field(default="", max_length=160)
    job_description: str = Field(default="", max_length=4000)


class Revision(Strict):
    expected_revision: int = Field(ge=0)


class Decision(Revision):
    block_id: str
    before: str
    status: Literal["accepted", "skipped", "undo"]
    text: str = Field(default="", max_length=1200)


def fail(code, message, status=409):
    raise ApiError(status, code, message)


def record_request(db, workspace, key, identity, create):
    if not re.fullmatch(r"[\w.-]{1,128}", key, re.ASCII):
        fail("invalid_key", "Supply an Idempotency-Key for this change.", 422)
    digest = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    existing = db.execute("SELECT digest,ticket FROM review_requests WHERE workspace=? AND key=?",
                          (workspace, key)).fetchone()
    if existing:
        if existing["digest"] != digest:
            fail("key_conflict", "This request key was used for another operation.")
        return json.loads(existing["ticket"])
    ticket = create()
    db.execute("INSERT INTO review_requests VALUES (?,?,?,?)", (workspace, key, digest, json.dumps(ticket)))
    return ticket


def source_row(db, workspace, rid):
    row = db.execute("""SELECT r.*,j.state,j.result FROM resumes r JOIN jobs j ON r.job_id=j.id
                        WHERE r.workspace=? AND r.id=?""", (workspace, rid)).fetchone()
    if not row:
        fail("not_found", "Open a resume from this workspace.", 404)
    scan = json.loads(row["result"] or "null") or {}
    if scan.get("state") != "ready":
        fail("scan_required", "Complete the resume scan and any corrections first.")
    return row, scan["blocks"]


def review_row(db, workspace, rid):
    row = db.execute("""SELECT v.*,j.state,j.error,j.result FROM reviews v JOIN jobs j ON j.id=v.job_id
                        JOIN resumes r ON r.id=v.resume_id WHERE v.id=? AND r.workspace=?""",
                     (rid, workspace)).fetchone()
    if not row:
        fail("not_found", "Review unavailable in this workspace.", 404)
    return row


def require_revision(row, expected):
    if row["state"] != "succeeded" or row["revision"] != expected:
        fail("revision_conflict", "This review changed. Reload the saved decisions and try again.")
    opts = json.loads(row["options"])
    if opts["kind"] != "improve" or opts["mode"] != "review":
        fail("editing_unavailable", "Open the original improvement review to edit your resume.")


def install_reviews(router, store, owner, check_origin):
    @router.post("/resumes/{rid}/reviews", status_code=202)
    def start(rid: str, options: Options, request: Request):
        check_origin(request)
        workspace, _ = owner(request)
        opts = options.model_dump()
        opts["job_description"] = opts["job_description"].strip()
        opts["target_role"] = opts["target_role"].strip()
        if opts["kind"] == "roast" and (opts["mode"] != "review" or opts["job_description"] or opts["target_role"]):
            fail("invalid_options", "Use job details and scoring with the improvement review.", 422)
        encoded = json.dumps(opts, sort_keys=True)
        with store.transaction(write=True) as db:
            source, _ = source_row(db, workspace, rid)
            def create():
                old = db.execute("""SELECT v.id,v.job_id,j.state FROM reviews v JOIN jobs j ON j.id=v.job_id
                    WHERE resume_id=? AND options=? AND j.state!='failed' ORDER BY v.rowid DESC LIMIT 1""",
                                 (rid, encoded)).fetchone()
                if old:
                    return {"resource_id": old["id"], "job_id": old["job_id"], "state": old["state"]}
                if source["mode"] != "local" and store.settings.local_only:
                    fail("mode_changed", "This resume uses hosted reviews. Upload a copy in local mode.")
                job, review = uuid4().hex, uuid4().hex
                db.execute("INSERT INTO jobs(id,kind,account,state,available) VALUES (?,'resume_review',?,'queued',?)",
                           (job, store.settings.sarvam.account_ref, time.time()))
                db.execute("INSERT INTO reviews(id,resume_id,job_id,options) VALUES (?,?,?,?)", (review,rid,job,encoded))
                return {"resource_id": review, "job_id": job, "state": "queued"}
            return record_request(db, workspace, request.headers.get("idempotency-key",""), ["start",rid,opts], create)

    @router.get("/reviews/{rid}")
    def read(rid: str, request: Request):
        workspace, _ = owner(request)
        with store.transaction() as db:
            row = review_row(db, workspace, rid)
            source, blocks = source_row(db, workspace, row["resume_id"])
            decisions = json.loads(row["decisions"])
            return JSONResponse({"id": rid, "resume_id": source["id"], "state": row["state"], "error": row["error"],
                "mode": source["mode"], "options": json.loads(row["options"]), "result": json.loads(row["result"] or "null"),
                "revision": row["revision"], "decisions": decisions, "preview": assembly(blocks, decisions)},
                headers={"Cache-Control": "no-store"})

    @router.patch("/reviews/{rid}/decisions")
    def decide(rid: str, change: Decision, request: Request):
        check_origin(request)
        workspace, _ = owner(request)
        with store.transaction(write=True) as db:
            row = review_row(db, workspace, rid)
            require_revision(row, change.expected_revision)
            proposed = next((e for e in json.loads(row["result"])["edits"] if e["block_id"] == change.block_id), None)
            if not proposed or proposed["before"] != change.before:
                fail("stale_block", "The quoted line does not belong to this review.")
            decisions = json.loads(row["decisions"])
            if change.status == "undo":
                decisions.pop(change.block_id, None)
            else:
                text = change.text.strip() if change.status == "accepted" else change.before
                if not text or len(text.splitlines()) != 1 or any(ord(c) < 32 for c in text):
                    fail("invalid_edit", "Enter a single nonempty line for this replacement.", 422)
                decisions[change.block_id] = {"status": change.status, "text": text}
            db.execute("UPDATE reviews SET decisions=?,revision=revision+1 WHERE id=?", (json.dumps(decisions), rid))
        return {"revision": change.expected_revision + 1}

    @router.post("/reviews/{rid}/apply", status_code=202)
    def apply(rid: str, change: Revision, request: Request):
        check_origin(request)
        workspace, _ = owner(request)
        with store.transaction(write=True) as db:
            row = review_row(db, workspace, rid)
            def create():
                require_revision(row, change.expected_revision)
                old = db.execute("""SELECT r.id,r.job_id,j.state FROM applied_drafts a JOIN resumes r ON r.id=a.resume_id
                    JOIN jobs j ON j.id=r.job_id WHERE review_id=? AND revision=?""", (rid, row["revision"])).fetchone()
                if old and old["state"] != "failed":
                    return {"resource_id": old["id"], "job_id": old["job_id"], "state": old["state"]}
                source, blocks = source_row(db, workspace, row["resume_id"])
                text = assembly(blocks, json.loads(row["decisions"]))
                if len(text) > MAX_TEXT:
                    fail("draft_too_long", "Shorten your edits before saving this resume.", 422)
                data = text.encode()
                name = PurePath(source["name"]).stem[:230] + "-revised.txt"
                ticket = queue_scan(db, workspace, source["id"], name, "txt", data, "draft:"+uuid4().hex,
                                    hashlib.sha256(data).hexdigest(), source["mode"], store.settings.sarvam.account_ref)
                db.execute("INSERT OR REPLACE INTO applied_drafts VALUES (?,?,?)", (rid, row["revision"], ticket["resource_id"]))
                return ticket
            return record_request(db, workspace, request.headers.get("idempotency-key",""), ["apply",rid,change.expected_revision], create)

    @router.get("/resumes/{rid}/export")
    def export(rid: str, request: Request, format: Literal["txt"]="txt"):
        workspace, _ = owner(request)
        with store.transaction() as db:
            source, blocks = source_row(db, workspace, rid)
        filename = PurePath(source["name"]).stem + ".txt"
        return PlainTextResponse(assembly(blocks, {}), headers={"Cache-Control":"no-store",
            "Content-Disposition":"attachment; filename*=UTF-8''" + quote(filename, safe="")})
