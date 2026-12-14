"""Browser workspace ownership, input validation and asynchronous resume resources."""
import hashlib
import json
import re
import secrets
import time
from pathlib import PureWindowsPath
from uuid import uuid4

from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from .ingest import InputError, MAX_UPLOAD, validate

COOKIE = "prepbit_workspace"
ROOT = "/api/v1"


class ApiError(Exception):
    def __init__(self, status, code, message):
        self.status = status
        self.code = code
        self.message = message


def safe_name(value):
    if not isinstance(value, str):
        raise InputError("A filename is required.")
    name = PureWindowsPath(value).name
    if not name.strip() or len(name) > 255 or any(ord(c) < 32 for c in name):
        raise InputError("Choose a shorter, readable filename.")
    try:
        name.encode("utf-8")
    except UnicodeError:
        raise InputError("Choose a readable filename.") from None
    return name


async def bounded_body(request):
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_UPLOAD + 65536:
            raise InputError("Choose a resume up to 5 MB.", 413)
        yield chunk


async def read_input(request, correction):
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if content_type == "application/json":
        raw = bytearray()
        async for chunk in bounded_body(request):
            raw.extend(chunk)
        try:
            obj = json.loads(raw)
            if not isinstance(obj, dict) or not isinstance(obj.get("text"), str):
                raise ValueError()
            name = safe_name(obj.get("filename", "Pasted resume.txt"))
            data = obj["text"].encode("utf-8")
        except (ValueError, RecursionError):
            raise InputError("Supply resume text and an optional filename.") from None
        kind = validate("pasted.txt", data)
    elif content_type == "multipart/form-data" and not correction:
        # The body is capped before the parser spools any files.
        buf = bytearray()
        async for chunk in bounded_body(request):
            buf.extend(chunk)

        async def chunks():
            yield bytes(buf)
            yield b""

        try:
            form = await MultiPartParser(request.headers, chunks(), max_files=1, max_fields=0).parse()
        except (MultiPartException, ValueError):
            raise InputError("Choose one resume file.") from None
        try:
            upload = form.get("file")
            if not isinstance(upload, UploadFile):
                raise InputError("Choose one resume file.")
            name = safe_name(upload.filename)
            data = await upload.read(MAX_UPLOAD + 1)
            kind = validate(name, data)
        finally:
            await form.close()
    else:
        raise InputError("Use a resume file or a JSON text submission.", 415)
    return name, kind, data


def queue_scan(db, workspace_id, parent, name, kind, data, key, digest, mode, account):
    resource, job, now = uuid4().hex, uuid4().hex, time.time()
    db.execute("INSERT INTO jobs(id,kind,account,state,available) VALUES (?,'resume_scan',?,'queued',?)",
               (job, account, now))
    db.execute("""INSERT INTO resumes(id,workspace,parent_id,job_id,name,kind,size,source,
                  request_key,digest,created,mode,stage) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
               (resource, workspace_id, parent, job, name, kind, len(data), data, key, digest, now, mode, "Queued"))
    return {"resource_id": resource, "job_id": job, "state": "queued"}


def install(app: FastAPI, store):
    router = APIRouter(prefix=ROOT)
    settings = store.settings
    mode = "local" if settings.local_only else "sarvam"
    origins = {settings.server.listen_origin, settings.server.dev_ui_origin}

    @app.exception_handler(ApiError)
    async def error_response(_, exc):
        return JSONResponse({"code": exc.code, "message": exc.message, "retryable": False,
                             "resource_id": None}, status_code=exc.status)

    @app.exception_handler(InputError)
    async def input_error(_, exc):
        return JSONResponse({"code": "invalid_resume", "message": str(exc), "retryable": False,
                             "resource_id": None}, status_code=exc.status)

    def check_origin(request):
        origin = request.headers.get("origin")
        if (origin and origin not in origins) or request.headers.get("sec-fetch-site") == "cross-site":
            raise ApiError(403, "invalid_origin", "Open Prepbit at its configured studio address.")

    def owner(request, required=True):
        token = request.cookies.get(COOKIE, "")
        digest = hashlib.sha256(token.encode()).hexdigest()
        with store.transaction() as db:
            row = db.execute("SELECT expires FROM workspaces WHERE token_hash=? AND expires>?",
                             (digest, time.time())).fetchone()
        if row:
            return digest, row["expires"]
        if required:
            raise ApiError(401, "workspace_required", "Open a new workspace to continue.")
        return None, None

    @router.post("/workspaces")
    def workspace(request: Request):
        check_origin(request)
        workspace_id, expiry = owner(request, required=False)
        token = None
        if not workspace_id:
            token = secrets.token_urlsafe(32)
            expiry = time.time() + settings.storage.history_days * 86400
            with store.transaction(write=True) as db:
                db.execute("INSERT INTO workspaces VALUES (?,?)", (hashlib.sha256(token.encode()).hexdigest(), expiry))
        response = JSONResponse({"mode": mode, "ocr": not settings.local_only and settings.sarvam.document_ocr_enabled,
                                 "expires_at": expiry}, headers={"Cache-Control": "no-store"})
        if token:
            response.set_cookie(COOKIE, token, max_age=settings.storage.history_days * 86400,
                                httponly=True, samesite="strict", path=ROOT)
        return response

    async def submit(request, parent=None):
        check_origin(request)
        workspace_id, _ = owner(request)
        shown_mode = request.headers.get("x-scan-mode")
        if shown_mode and shown_mode != mode:
            raise ApiError(409, "mode_changed", "Processing mode changed. Reload the studio before uploading.")
        key = request.headers.get("idempotency-key", "")
        if not re.fullmatch(r"[\w.-]{1,128}", key, re.ASCII):
            raise ApiError(422, "invalid_key", "Supply an Idempotency-Key for this submission.")
        name, kind, data = await read_input(request, parent is not None)
        digest = hashlib.sha256(json.dumps([parent, name, kind]).encode() + b"\0" + data).hexdigest()
        with store.transaction(write=True) as db:
            if parent and not db.execute("SELECT 1 FROM resumes WHERE id=? AND workspace=?",
                                         (parent, workspace_id)).fetchone():
                raise ApiError(404, "not_found", "Resume unavailable in this workspace.")
            old = db.execute("""SELECT r.id,r.job_id,r.digest,j.state FROM resumes r JOIN jobs j ON j.id=r.job_id
                WHERE workspace=? AND request_key=?""", (workspace_id, key)).fetchone()
            if old:
                if old["digest"] != digest:
                    raise ApiError(409, "key_conflict", "This key was already used for different resume content.")
                return {"resource_id": old["id"], "job_id": old["job_id"], "state": old["state"]}
            return queue_scan(db, workspace_id, parent, name, kind, data, key, digest, mode, settings.sarvam.account_ref)

    @router.post("/resumes", status_code=202)
    async def upload(request: Request):
        return await submit(request)

    @router.post("/resumes/{resume_id}/corrections", status_code=202)
    async def correct(resume_id: str, request: Request):
        return await submit(request, resume_id)

    def lookup(request, identity, *, job=False):
        workspace_id, _ = owner(request)
        clause = "r.job_id=?" if job else "r.id=?"
        with store.transaction() as db:
            row = db.execute("""SELECT r.id,r.parent_id,r.job_id,r.name,r.size,r.mode,r.stage,
                j.state,j.result,j.error FROM resumes r JOIN jobs j ON r.job_id=j.id
                WHERE r.workspace=? AND """ + clause, (workspace_id, identity)).fetchone()
        if not row:
            raise ApiError(404, "not_found", "This item is unavailable in your workspace.")
        return row

    @router.get("/jobs/{job_id}")
    def job_status(job_id: str, request: Request):
        workspace_id, _ = owner(request)
        with store.transaction() as db:
            interview = interview_job(db, workspace_id, job_id)
            if interview:
                return JSONResponse(interview, headers={"Cache-Control": "no-store"})
            review = db.execute("""SELECT v.id,j.state,j.error FROM reviews v JOIN jobs j ON v.job_id=j.id
                JOIN resumes r ON r.id=v.resume_id WHERE j.id=? AND r.workspace=?""", (job_id, workspace_id)).fetchone()
        if review:
            return JSONResponse({"state": review["state"], "stage": "Reviewing resume", "error": review["error"],
                "resource_id": review["id"], "result_url": f"{ROOT}/reviews/{review['id']}"},
                headers={"Cache-Control": "no-store"})
        row = lookup(request, job_id, job=True)
        return JSONResponse({"state": row["state"], "stage": row["stage"], "resource_id": row["id"],
                             "error": row["error"], "result_url": f"{ROOT}/resumes/{row['id']}"},
                            headers={"Cache-Control": "no-store"})

    @router.get("/resumes/{resume_id}")
    def resume(resume_id: str, request: Request):
        row = dict(lookup(request, resume_id))
        payload = json.loads(row.pop("result") or "null") or {}
        return JSONResponse({**row, **payload}, headers={"Cache-Control": "no-store"})

    from .review_api import install_reviews
    from .interview_api import install_interviews, interview_job
    from .report_api import install_reports
    install_reviews(router, store, owner, check_origin)
    install_interviews(router, store, owner, check_origin)
    install_reports(router, store, owner, check_origin)
    app.include_router(router)
