"""Browser-owned interview sessions and versioned, exactly-once turn submissions."""
import hashlib
import json
import time
from typing import Literal
from uuid import uuid4

from fastapi import Request
from fastapi.responses import JSONResponse, Response
from pydantic import Field

from .interviews import signature
from .feedback import ensure_report
from .review_api import fail, record_request, source_row
from .reviews import Strict
from .smoke import PREVIEW_TEXT, preview_path
from .speech import MAX_WAV, inspect_wav
from .providers import ProviderError


class InterviewOptions(Strict):
    resume_version_id: str
    voice_alias: str
    target_role: str = Field(default="", max_length=80)
    question_count: int = Field(default=3, ge=3, le=5)
    plan: Literal["free"] = "free"


class Answer(Strict):
    confirmed_text: str = Field(min_length=1, max_length=12000)
    mode: Literal["typed", "spoken"] = "typed"
    take_id: str | None = None


class Finish(Strict):
    question_id: str
    confirmed_text: str = Field(default="", max_length=12000)
    take_id: str | None = None


def new_job(db, kind, account):
    job = uuid4().hex
    db.execute("INSERT INTO jobs(id,kind,account,state,available) VALUES (?,?,?,'queued',?)",
               (job,kind,account,time.time()))
    return job


def create_interview(db, store, workspace, opts):
    source, _ = source_row(db, workspace, opts.resume_version_id)
    voice = signature(store.settings, opts.voice_alias)
    if not voice:
        fail("unknown_voice", "Choose an available interviewer voice.", 422)
    if source["mode"] != "local" and store.settings.local_only:
        fail("mode_changed", "Upload a local copy to practice with local questions.")
    job = new_job(db,"interview_plan",store.settings.sarvam.account_ref)
    session = uuid4().hex
    db.execute("""INSERT INTO interviews(id,resume_id,job_id,role,voice,voice_signature,count)
        VALUES (?,?,?,?,?,?,?)""",(session,source["id"],job,opts.target_role.strip(),opts.voice_alias,voice,opts.question_count))
    return {"resource_id":session,"job_id":job,"state":"queued"}


def session_row(db, workspace, session):
    row = db.execute("""SELECT i.*, r.mode,j.state AS job_state,j.error,j.result FROM interviews i
        JOIN resumes r ON i.resume_id=r.id JOIN jobs j ON i.job_id=j.id WHERE i.id=? AND r.workspace=?""",
        (session, workspace)).fetchone()
    if not row:
        fail("not_found","This interview is unavailable in your workspace.",404)
    return row


def current_turn(db, session):
    return db.execute("""SELECT * FROM interview_turns WHERE interview_id=? AND answer IS NULL
        ORDER BY ordinal LIMIT 1""",(session,)).fetchone()


def snapshot(db, workspace, session, max_seconds):
    row = session_row(db, workspace, session)
    state = {"queued":"planning","running":"planning","succeeded":"ready","failed":"failed"}[row["job_state"]]
    if row["started"]:
        state = "finished" if row["finished"] else "active"
    turns = []
    for q in db.execute("""SELECT t.*, j.result AS speech,
            (SELECT id FROM takes WHERE question_id=t.id ORDER BY created DESC LIMIT 1) AS latest_take
            FROM interview_turns t LEFT JOIN jobs j ON j.id=t.take_id WHERE interview_id=? ORDER BY ordinal""",(session,)):
        speech = json.loads(q["speech"]) if q["speech"] else None
        turns.append({**json.loads(q["prompt"]), "id":q["id"], "answer":q["answer"], "take_id":q["take_id"],
                      "latest_take":q["latest_take"], "delivery": {"timing":speech["timing"],"events":speech["events"],
                      "reason":speech["reason"]} if speech else None})
    return {"id":session,"resume_id":row["resume_id"],"target_role":row["role"],"voice_alias":row["voice"],
            "count":row["count"],"state":state,"started":row["started"],"finished":row["finished"],
            "turns":turns,"mode":row["mode"],"error":row["error"],"max_take_seconds":max_seconds,
            "report_url":"/api/v1/interviews/"+session+"/report" if row["finished"] else None}


def interview_job(db, workspace, job_id):
    report = db.execute("""SELECT i.id,j.state,j.error FROM reports p JOIN jobs j ON p.job_id=j.id
        JOIN interviews i ON i.id=p.interview_id JOIN resumes r ON i.resume_id=r.id
        WHERE j.id=? AND r.workspace=?""",(job_id,workspace)).fetchone()
    if report:
        return {"resource_id":report["id"],"state":report["state"],"error":report["error"],"stage":"Reviewing answers",
                "result_url":"/api/v1/interviews/"+report["id"]+"/report"}
    take = take_row(db, workspace, job_id)
    if take:
        return {"resource_id":job_id,"state":take["state"],"error":take["error"],"stage":"Processing recording",
                "result_url":"/api/v1/takes/"+job_id}
    row = db.execute("""SELECT i.id,j.state,j.error FROM interviews i JOIN resumes r ON i.resume_id=r.id
        JOIN jobs j ON j.id=i.job_id WHERE i.job_id=? AND r.workspace=?""",(job_id,workspace)).fetchone()
    if row:
        return {"resource_id":row["id"],"state":row["state"],"stage":"Preparing questions","error":row["error"],
                "result_url":"/api/v1/interviews/"+row["id"]}
    row = db.execute("""SELECT j.state,j.error FROM interview_audio a JOIN jobs j ON a.job_id=j.id
        WHERE j.id=? AND a.workspace=?""",(job_id,workspace)).fetchone()
    if row:
        return {"resource_id":job_id,"state":row["state"],"stage":"Preparing interviewer audio","error":row["error"],
                "result_url":"/api/v1/interview-audio/"+job_id}


def audio_ticket(db, store, workspace, alias, sig, phrase, mode):
    if mode == "local" or store.settings.local_only:
        fail("local_audio","Azure playback requires live mode. You can continue with the written question.",503)
    old = db.execute("""SELECT a.job_id,j.state,j.available FROM interview_audio a JOIN jobs j ON j.id=a.job_id
        WHERE workspace=? AND signature=? AND phrase=?""",(workspace,sig,phrase)).fetchone()
    if old:
        job = old["job_id"]
        state = old["state"]
        if state == "failed":
            if time.time() < old["available"] + 60 or sig != signature(store.settings, alias):
                fail("voice_unavailable","Interviewer audio is unavailable. You can continue by typing.",503)
            # A later playback request may retry a recovered service. Concurrent callers share that job.
            db.execute("UPDATE jobs SET state='queued',attempts=0,error=NULL,available=? WHERE id=?", (time.time(),job))
            state = "queued"
    else:
        if sig != signature(store.settings,alias):
            fail("voice_configuration_changed","Voice settings changed. Continue with the written question.",409)
        job = new_job(db,"interview_audio",store.settings.azure_speech.account_ref)
        db.execute("INSERT INTO interview_audio(job_id,workspace,signature,voice,phrase) VALUES(?,?,?,?,?)",
                   (job,workspace,sig,alias,phrase))
        state = "queued"
    return {"resource_id":job,"job_id":job,"state":state,"url":"/api/v1/interview-audio/"+job}


def question_row(db, workspace, qid):
    row = db.execute("""SELECT t.*,i.voice,i.voice_signature,i.finished,r.mode FROM interview_turns t JOIN interviews i
        ON t.interview_id=i.id JOIN resumes r ON r.id=i.resume_id WHERE t.id=? AND r.workspace=?""",(qid,workspace)).fetchone()
    if not row:
        fail("not_found","Question unavailable in this workspace.",404)
    return row


def take_row(db, workspace, take):
    return db.execute("""SELECT a.id,a.question_id,j.state,j.error FROM takes a JOIN jobs j ON j.id=a.id
        JOIN interview_turns t ON t.id=a.question_id JOIN interviews i ON i.id=t.interview_id
        JOIN resumes r ON r.id=i.resume_id WHERE a.id=? AND r.workspace=?""", (take,workspace)).fetchone()


def confirm_answer(db, qid, text, take, now):
    if take:
        recording = db.execute("""SELECT r.mode,j.result FROM takes a JOIN jobs j ON a.id=j.id
            JOIN interview_turns t ON t.id=a.question_id JOIN interviews i ON i.id=t.interview_id
            JOIN resumes r ON r.id=i.resume_id
            WHERE a.id=? AND a.question_id=? AND j.state='succeeded'""", (take,qid)).fetchone()
        if not recording:
            fail("invalid_take","Choose a completed recording for this question.")
        if recording["mode"] != "local" and not json.loads(recording["result"])["transcript"].strip():
            fail("empty_transcript","Record again or submit a typed answer.",422)
    db.execute("UPDATE interview_turns SET answer=?,answered=?,take_id=? WHERE id=?", (text,now,take,qid))


def install_interviews(router, store, owner, check_origin):
    max_seconds = store.settings.limits.max_take_seconds

    @router.post("/questions/{qid}/takes", status_code=202)
    async def upload_take(qid: str, request: Request):
        check_origin(request)
        workspace,_ = owner(request)
        with store.transaction() as db:
            question_row(db,workspace,qid)
        if request.headers.get("content-type","").split(";")[0] != "audio/wav":
            fail("invalid_recording","Send a mono PCM16 WAV recording.",415)
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > MAX_WAV:
                fail("recording_too_large","Record a shorter answer (32 MiB maximum).",413)
            data.extend(chunk)
        try:
            duration,_ = inspect_wav(data,max_seconds)
        except ProviderError as exc:
            fail(exc.code,"Send a complete mono PCM16 WAV within the recording time limit.",422)
        with store.transaction(write=True) as db:
            q = question_row(db,workspace,qid)
            def create_take():
                current = current_turn(db,q["interview_id"])
                if q["finished"] or not current or current["id"] != qid:
                    fail("turn_changed","Record an answer to the current question.")
                if store.settings.local_only and q["mode"] != "local":
                    fail("local_mode","Hosted transcription is unavailable. You can type your answer.",503)
                job = new_job(db,"answer_speech",store.settings.sarvam.account_ref)
                db.execute("INSERT INTO takes VALUES(?,?,?,?,?)",(job,qid,time.time(),duration,data))
                return {"job_id":job,"resource_id":job,"state":"queued"}
            return record_request(db,workspace,request.headers.get("idempotency-key",""),
                                  ["record",qid,hashlib.sha256(data).hexdigest()],create_take)

    @router.get("/takes/{take}")
    def read_take(take: str, request: Request):
        workspace,_ = owner(request)
        with store.transaction() as db:
            row = take_row(db,workspace,take)
            if not row:
                fail("not_found","This recording is unavailable in your workspace.",404)
            raw = db.execute("SELECT result FROM jobs WHERE id=?", (take,)).fetchone()[0]
            return JSONResponse({**dict(row),"result":json.loads(raw or "null")},headers={"Cache-Control":"private, no-store"})
    @router.post("/interviews", status_code=202)
    def create(opts: InterviewOptions, request: Request):
        check_origin(request)
        workspace,_ = owner(request)
        if opts.question_count != 3:
            fail("free_session_limit","A free interview includes three questions.",422)
        with store.transaction(write=True) as db:
            return record_request(db,workspace,request.headers.get("idempotency-key",""),["interview",opts.model_dump()],
                                  lambda: create_interview(db,store,workspace,opts))

    @router.get("/interviews/{session}")
    def read(session: str, request: Request):
        workspace,_ = owner(request)
        with store.transaction() as db:
            return JSONResponse(snapshot(db,workspace,session,max_seconds), headers={"Cache-Control":"private, no-store"})

    @router.post("/interviews/{session}/start")
    def start(session: str, request: Request):
        check_origin(request)
        workspace,_ = owner(request)
        with store.transaction(write=True) as db:
            row = session_row(db,workspace,session)
            if row["job_state"] != "succeeded":
                fail("plan_unavailable","Wait for a ready question plan.")
            if row["started"] is None:
                for q in json.loads(row["result"])["questions"]:
                    db.execute("INSERT INTO interview_turns(id,interview_id,ordinal,prompt) VALUES (?,?,?,?)",
                               (uuid4().hex,session,q["ordinal"],json.dumps(q)))
                db.execute("UPDATE interviews SET started=? WHERE id=?",(time.time(),session))
            return snapshot(db,workspace,session,max_seconds)

    @router.put("/questions/{qid}/answer")
    def answer(qid: str, body: Answer, request: Request):
        check_origin(request)
        workspace,_ = owner(request)
        text = body.confirmed_text.strip()
        if (body.mode == "spoken") != bool(body.take_id):
            fail("invalid_take","Spoken answers require their recording ID.",422)
        if not text:
            fail("empty_answer","Enter an answer before continuing.",422)
        with store.transaction(write=True) as db:
            q = question_row(db,workspace,qid)
            session = q["interview_id"]
            def commit():
                row = session_row(db,workspace,session)
                current = current_turn(db,session)
                if row["finished"] or not current or current["id"] != qid:
                    fail("turn_changed","This question has already advanced. Reload the session.")
                now = time.time()
                confirm_answer(db,qid,text,body.take_id,now)
                if not current_turn(db,session):
                    db.execute("UPDATE interviews SET finished=? WHERE id=?",(now,session))
                    ensure_report(db,store.settings,session)
                return {"id":session}
            identity = ["answer",qid,text] + ([body.take_id] if body.take_id else [])
            record_request(db,workspace,request.headers.get("idempotency-key",""),identity,commit)
            return snapshot(db,workspace,session,max_seconds)

    @router.post("/interviews/{session}/finish")
    def finish(session: str, body: Finish, request: Request):
        check_origin(request)
        workspace,_ = owner(request)
        with store.transaction(write=True) as db:
            row = session_row(db,workspace,session)
            def commit():
                current = current_turn(db,session)
                if row["finished"] or not current or current["id"] != body.question_id:
                    fail("turn_changed","The current turn changed. Reload the session.")
                now = time.time()
                if body.confirmed_text.strip():
                    confirm_answer(db,current["id"],body.confirmed_text.strip(),body.take_id,now)
                db.execute("UPDATE interviews SET finished=? WHERE id=?",(now,session))
                ensure_report(db,store.settings,session)
                return {"id":session}
            record_request(db,workspace,request.headers.get("idempotency-key",""),["finish",session,body.model_dump(exclude_none=True)],commit)
            return snapshot(db,workspace,session,max_seconds)

    @router.post("/resumes/{rid}/voices/{alias}/preview")
    def preview(rid: str, alias: str, request: Request, response: Response):
        check_origin(request)
        workspace,_ = owner(request)
        with store.transaction(write=True) as db:
            source,_ = source_row(db,workspace,rid)
            sig = signature(store.settings,alias)
            if not sig:
                fail("unknown_voice","Choose an available voice.",404)
            if source["mode"] != "local" and not store.settings.local_only and preview_path(store.settings,alias).is_file():
                return {"url":f"/api/v1/voices/{alias}/sample","state":"succeeded"}
            ticket = audio_ticket(db,store,workspace,alias,sig,PREVIEW_TEXT,source["mode"])
            response.status_code = 200 if ticket["state"] == "succeeded" else 202
            return ticket

    @router.get("/questions/{qid}/audio")
    def audio(qid: str, request: Request, response: Response):
        check_origin(request)
        workspace,_ = owner(request)
        with store.transaction(write=True) as db:
            q = question_row(db,workspace,qid)
            if q["answer"] is None:
                current = current_turn(db,q["interview_id"])
                if q["finished"] or not current or current["id"] != qid:
                    fail("future_turn","Audio is available when the question is reached.")
            ticket = audio_ticket(db,store,workspace,q["voice"],q["voice_signature"],json.loads(q["prompt"])["question"],q["mode"])
            if ticket["state"] == "succeeded":
                return clip_response(db, workspace, ticket["job_id"])
            response.status_code = 202
            return ticket

    def clip_response(db, workspace, job):
        row = db.execute("SELECT wav FROM interview_audio WHERE workspace=? AND job_id=?",(workspace,job)).fetchone()
        if not row or row["wav"] is None:
            fail("audio_unavailable","Audio is unavailable.",404)
        return Response(row["wav"],media_type="audio/wav",headers={"Cache-Control":"private, no-store"})

    @router.get("/interview-audio/{job}")
    def clip(job: str, request: Request):
        workspace,_ = owner(request)
        with store.transaction() as db:
            return clip_response(db,workspace,job)
