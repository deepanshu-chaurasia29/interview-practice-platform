"""Workspace-owned feedback, practice history and deletion."""
import json
import time

from fastapi import Request
from fastapi.responses import JSONResponse

from .feedback import ensure_report
from .interview_api import session_row
from .retention import purge
from .review_api import fail


def private(data):
    return JSONResponse(data,headers={"Cache-Control":"private, no-store"})


def install_reports(router, store, owner, check_origin):
    @router.get("/interviews/{session}/report")
    def report(session: str, request: Request):
        workspace,_ = owner(request)
        with store.transaction() as db:
            row = session_row(db,workspace,session)
            if row["finished"] is None:
                fail("interview_active","Finish the interview to review feedback.")
            job = db.execute("""SELECT j.id,j.state,j.result,j.error FROM reports p JOIN jobs j ON p.job_id=j.id
                                WHERE p.interview_id=?""",(session,)).fetchone()
            if not job:
                return private({"state":"unprepared","result":None})
            return private({"job_id":job["id"],"resource_id":session,"state":job["state"],"error":job["error"],
                            "result":json.loads(job["result"] or "null")})

    @router.post("/interviews/{session}/report")
    def prepare(session: str, request: Request):
        check_origin(request)
        workspace,_ = owner(request)
        with store.transaction(write=True) as db:
            row = session_row(db,workspace,session)
            if row["finished"] is None:
                fail("interview_active","Finish the interview first.")
            job = ensure_report(db,store.settings,session)
            status = db.execute("SELECT j.state,j.account,p.model FROM jobs j JOIN reports p ON p.job_id=j.id WHERE j.id=?",(job,)).fetchone()
            if status["state"] == "failed":
                if row["mode"] != "local" and (store.settings.local_only or status["account"] != store.settings.sarvam.account_ref
                                                or status["model"] != store.settings.sarvam.chat_model):
                    fail("account_changed","Restore the session’s provider settings to retry its report.")
                # An explicit retry permits resending only incomplete calls. Keep validated answers.
                db.execute("DELETE FROM scan_steps WHERE job_id=? AND step LIKE '%-sending'",(job,))
                db.execute("UPDATE jobs SET state='queued',attempts=0,error=NULL,available=? WHERE id=?",(time.time(),job))
            return private({"resource_id":session,"job_id":job})

    @router.get("/history")
    def history(request: Request):
        workspace,_ = owner(request)
        with store.transaction() as db:
            entries = []
            for r in db.execute("SELECT id,name,created FROM resumes WHERE workspace=?",(workspace,)):
                entries.append({"kind":"resume","id":r["id"],"resume_id":r["id"],"name":r["name"],"time":r["created"]})
            for v in db.execute("""SELECT v.id,v.resume_id,v.options,r.name,j.available FROM reviews v
                JOIN jobs j ON j.id=v.job_id JOIN resumes r ON r.id=v.resume_id WHERE r.workspace=?
                AND j.state='succeeded'""",(workspace,)):
                opts = json.loads(v["options"])
                if opts["mode"] == "review":
                    entries.append({"kind":opts["kind"],"id":v["id"],"resume_id":v["resume_id"],"name":v["name"],
                                    "time":v["available"],"role":opts["target_role"],"description":opts["job_description"]})
            for i in db.execute("""SELECT i.*,r.name,j.available FROM interviews i JOIN resumes r ON i.resume_id=r.id
                JOIN jobs j ON j.id=i.job_id WHERE r.workspace=? AND j.state!='failed'""",(workspace,)):
                entries.append({"kind":"interview","id":i["id"],"resume_id":i["resume_id"],"name":i["name"],
                                "time":i["finished"] or i["started"] or i["available"],"job_id":i["job_id"],
                                "finished":i["finished"],"role":i["role"]})
            return private(sorted(entries,key=lambda e:e["time"],reverse=True))

    @router.delete("/interviews/{session}")
    def delete_session(session: str, request: Request):
        check_origin(request)
        workspace,_ = owner(request)
        with store.transaction(write=True) as db:
            if purge(db,workspace,interview=session) is None:
                fail("not_found","This interview is unavailable.",404)
        return private({"deleted":session})

    @router.delete("/resumes/{rid}")
    def delete_family(rid: str, request: Request):
        check_origin(request)
        workspace,_ = owner(request)
        with store.transaction(write=True) as db:
            removed = purge(db,workspace,resume=rid)
            if removed is None:
                fail("not_found","This resume is unavailable.",404)
        return private({"resume_ids":removed})
