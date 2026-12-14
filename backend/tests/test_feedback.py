import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from unittest.mock import patch

import httpx

from prepbit.api import create_app
from prepbit.store import Store
from prepbit.worker import process
from fastapi.testclient import TestClient
from test_interviews import API, InterviewFixture, key
from test_speech import recording, response_words
import test_reviews


class Feedback(InterviewFixture):
    def setUp(self):
        super().setUp()
        self.seen = []
        self.reject_quote = False
        self.throttle_summary = False

    def transport(self, request):
        if request.url.path == "/speech-to-text":
            return httpx.Response(200,json=response_words())
        if not request.url.path.endswith("/chat/completions"):
            return super().transport(request)
        body = json.loads(request.content)
        name = body["response_format"]["json_schema"]["name"]
        fields = json.loads(body["messages"][1]["content"])
        if getattr(self,"release_flow",False):
            if name in ("resume_roast","ats_review","resume_edits"):
                return test_reviews.Reviews.mock_http(self, request)
            if name == "resume_scan":
                labels = {key: fields["section"] if "[contact]" not in text else "skip"
                          for key,text in fields["passages"].items()}
                return httpx.Response(200,json={"choices":[{"message":{"content":json.dumps(labels)}}]})
        if name not in ("feedback_priorities","answer_feedback"):
            return super().transport(request)
        self.seen.append((name,fields))
        if name == "answer_feedback":
            quotes = body["response_format"]["json_schema"]["schema"]["properties"]["answer_quote"]["enum"]
            self.assertTrue(all(q in fields["answer"] and "[contact]" not in q for q in quotes))
            output = {"status":"supported", "answer_quote":"fabricated answer" if self.reject_quote else quotes[0],
                      "observation":"You described your check.", "next_step":"Explain which run you used as the baseline."}
        elif self.throttle_summary:
            self.throttle_summary = False
            return httpx.Response(429)
        else:
            properties = body["response_format"]["json_schema"]["schema"]["properties"]
            self.assertEqual(properties["strengths"]["items"]["enum"],list(range(len(fields))))
            self.assertEqual(properties["strengths"]["minItems"],1)
            output = {"strengths":[0], "priorities":[len(fields)-1]}
        return httpx.Response(200,json={"choices":[{"message":{"content":json.dumps(output)}}]})

    def submit(self, qid, text, **extra):
        reply = self.api.put(f"{API}/questions/{qid}/answer",headers=key(),json={"confirmed_text":text,**extra})
        self.assertEqual(reply.status_code,200,reply.text)
        return reply.json()

    def test_full_five_turn_release_and_family_deletion(self):
        self.setup_mode(True)
        parent = self.rid
        for kind in ("roast","improve"):
            ticket = self.api.post(f"{API}/resumes/{parent}/reviews",json={"kind":kind},headers=key()).json()
            self.assertEqual(self.work(ticket)["state"],"succeeded")
        review = API+"/reviews/"+ticket["resource_id"]
        edit = self.api.get(review).json()["result"]["edits"][0]
        changed = "Built a SQL report to identify delays in clinic scheduling."
        decision = {"expected_revision":0,"block_id":edit["block_id"],"before":edit["before"],"status":"accepted","text":changed}
        rev = self.api.patch(review+"/decisions",json=decision).json()["revision"]
        child = self.api.post(review+"/apply",json={"expected_revision":rev},headers=key()).json()
        self.assertEqual(self.work(child)["state"],"succeeded")
        self.rid = child["resource_id"]
        self.assertIn(changed,self.api.get(f"{API}/resumes/{self.rid}/export").text)
        plan = subprocess.check_output([sys.executable,"-m","prepbit","plan-interview",self.rid,"--questions","5","--local"],text=True)
        url, session = self.start(json.loads(plan))
        for i,q in enumerate(session["turns"]):
            extra = {}
            if i % 2 == 0:
                take = self.api.post(f"{API}/questions/{q['id']}/takes",content=recording(1),
                                     headers={"Content-Type":"audio/wav",**key()}).json()
                self.assertEqual(self.work(take)["state"],"succeeded")
                extra = {"mode":"spoken","take_id":take["job_id"]}
            self.submit(q["id"],"I tested the weekly report against the clinic schedule.",**extra)
        envelope = self.api.get(url+"/report").json()
        self.assertEqual(self.work(envelope)["state"],"succeeded")
        # Reopen with a new application instance, same cookie and same durable store.
        reopened = self.enterContext(TestClient(create_app(self.cfg),base_url=self.cfg.server.listen_origin))
        reopened.cookies.update(self.api.cookies)
        report = reopened.get(url+"/report").json()["result"]
        self.assertEqual((report["planned"],report["answered"],report["spoken"],report["timed"]),(5,5,3,0))
        for q in report["turns"]:
            self.assertIn(q["answer_quote"],q["answer"])
        self.assertIn(changed,[q["source"] for q in report["turns"]])
        self.assertIn(session["id"],[entry["id"] for entry in reopened.get(API+"/history").json()])
        other = self.browser()
        self.assertEqual(other.get(url+"/report").status_code,404)
        self.assertEqual(other.delete(f"{API}/resumes/{parent}").status_code,404)
        self.assertEqual(set(reopened.delete(f"{API}/resumes/{self.rid}").json()["resume_ids"]),{parent,self.rid})
        for path in (url+"/report",review,API+"/takes/"+take["job_id"],API+"/jobs/"+envelope["job_id"]):
            self.assertEqual(reopened.get(path).status_code,404)
        self.assertEqual(reopened.get(API+"/history").json(),[])

    def test_hosted_corrected_answer_and_resume_after_throttle(self):
        self.setup_mode(False)
        url, session = self.start(self.create())
        qid = session["turns"][0]["id"]
        take = self.api.post(f"{API}/questions/{qid}/takes",content=recording(3),
                             headers={"Content-Type":"audio/wav",**key()}).json()
        self.assertEqual(self.work(take)["state"],"succeeded")
        self.submit(qid,"I compared the two query plans. Contact me at user@example.org.",mode="spoken",take_id=take["job_id"])
        self.submit(session["turns"][1]["id"],"I chose the faster version based on our baseline.")
        self.api.post(url+"/finish",json={"question_id":session["turns"][2]["id"]},headers=key()).raise_for_status()
        ticket = self.api.get(url+"/report").json()
        self.throttle_summary = True
        self.assertEqual(self.work(ticket)["state"],"queued")
        self.store = Store(self.cfg)
        with self.store.transaction(write=True) as db:
            db.execute("UPDATE jobs SET available=0 WHERE id=?",(ticket["job_id"],))
        self.assertEqual(self.work(ticket)["state"],"succeeded")

        report = self.api.get(url+"/report").json()["result"]
        self.assertEqual((report["answered"],report["planned"],report["spoken"],report["timed"]),(2,3,1,1))
        self.assertEqual(report["turns"][0]["delivery"]["events"][0]["kind"],"filler")
        payloads = [fields for name,fields in self.seen if name=="answer_feedback"]
        self.assertEqual(len(payloads),2)
        self.assertIn("I compared",payloads[0]["answer"])
        self.assertNotIn("user@example.org",json.dumps(self.seen))
        self.assertNotIn("I like SQL",json.dumps(self.seen))
        self.assertEqual(self.api.delete(url).status_code,200)
        self.assertEqual(self.api.get(f"{API}/resumes/{self.rid}").status_code,200)

    def test_hosted_release_flow_with_synthetic_credentials(self):
        self.release_flow, self.chat, self.fabricate = True, [], False
        self.setup_mode(False)
        upload = self.api.post(API+"/resumes",files={"file":("resume.txt",test_reviews.SOURCE.encode())},headers=key()).json()
        self.assertEqual(self.work(upload)["state"],"succeeded")
        parent = upload["resource_id"]
        for kind in ("roast","improve"):
            ticket = self.api.post(f"{API}/resumes/{parent}/reviews",json={"kind":kind},headers=key()).json()
            self.assertEqual(self.work(ticket)["state"],"succeeded")
        path = API+"/reviews/"+ticket["resource_id"]
        edit = self.api.get(path).json()["result"]["edits"][0]
        decision = {"expected_revision":0,"block_id":edit["block_id"],"before":edit["before"],"status":"accepted",
                    "text":"Maintained weekly clinic schedules to keep shifts up to date."}
        self.api.patch(path+"/decisions",json=decision).raise_for_status()
        draft = self.api.post(path+"/apply",json={"expected_revision":1},headers=key()).json()
        self.assertEqual(self.work(draft)["state"],"succeeded")
        self.rid = draft["resource_id"]
        self.assertIn(decision["text"],self.api.get(f"{API}/resumes/{self.rid}/export").text)
        plan = subprocess.check_output([sys.executable,"-m","prepbit","plan-interview",self.rid,"--questions","5"],text=True)
        url,session = self.start(json.loads(plan))
        for i,q in enumerate(session["turns"]):
            path = f"{API}/questions/{q['id']}"
            audio = self.api.get(path+"/audio").json()
            self.assertEqual(self.work(audio)["state"],"succeeded")
            self.assertTrue(self.api.get(path+"/audio").content.startswith(b"RIFF"))
            extra = {}
            if i != 2:
                take = self.api.post(path+"/takes",content=recording(3),headers={"Content-Type":"audio/wav",**key()}).json()
                self.assertEqual(self.work(take)["state"],"succeeded")
                extra = {"take_id":take["job_id"],"mode":"spoken"}
            self.submit(q["id"],"I tested a scheduling query and compared the results.",**extra)
        ticket = self.api.get(url+"/report").json()
        self.assertEqual(self.work(ticket)["state"],"succeeded")
        result = self.api.get(url+"/report").json()["result"]
        self.assertEqual((result["answered"],result["timed"],result["processing"]["validated_calls"]),(5,4,6))
        self.assertEqual(len(self.renders),5)
        self.assertEqual(self.api.get(url+"/report").json()["result"],result)
        self.assertIsNone(self.store.claim())
        self.assertEqual(self.api.delete(f"{API}/resumes/{parent}").status_code,200)
        self.assertEqual(self.api.get(url+"/report").status_code,404)

    def test_empty_legacy_race_and_expiration(self):
        self.setup_mode(True)
        url, session = self.start(self.create())
        body = {"question_id":session["turns"][0]["id"]}
        self.api.post(url+"/finish",json=body,headers=key()).raise_for_status()
        self.assertEqual(self.api.get(url+"/report").json()["result"]["answered"],0)
        with self.store.transaction(write=True) as db:
            db.execute("DELETE FROM reports WHERE interview_id=?",(session["id"],))
        self.assertEqual(self.api.get(url+"/report").json()["state"],"unprepared")
        self.api.post(url+"/report").raise_for_status()
        url, session = self.start(self.create())
        for q in session["turns"][:2]:
            self.submit(q["id"],"A typed answer.")
        qid = session["turns"][-1]["id"]
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(self.api.put,f"{API}/questions/{qid}/answer",json={"confirmed_text":"I tested it."},headers=key())
            last = pool.submit(self.api.post,url+"/finish",json={"confirmed_text":"I tested it.","question_id":qid},headers=key())
            self.assertEqual(sorted([first.result().status_code,last.result().status_code]),[200,409])
        ticket = self.api.get(url+"/report").json()
        self.assertEqual(self.work(ticket)["state"],"succeeded")
        self.assertIsNone(self.store.claim())
        with self.store.transaction(write=True) as db:
            db.execute("UPDATE workspaces SET expires=?",(time.time()-1,))
        self.store.heartbeat("test",[])
        with self.store.transaction() as db:
            for table in ("workspaces","resumes","interviews","reports","takes","review_requests"):
                self.assertEqual(db.execute("SELECT COUNT(*) FROM "+table).fetchone()[0],0)
        self.assertEqual(self.api.get(url+"/report").status_code,401)

    def test_invalid_output_account_rotation_and_explicit_retry(self):
        self.setup_mode(False)
        url, session = self.start(self.create())
        self.api.post(url+"/finish",json={"question_id":session["turns"][0]["id"],"confirmed_text":"I tested the query."},headers=key()).raise_for_status()
        ticket = self.api.get(url+"/report").json()
        self.reject_quote = True
        self.assertEqual(self.work(ticket)["error"],"unsupported_feedback")
        self.assertIsNone(self.api.get(url+"/report").json()["result"])
        self.assertEqual(self.api.post(url+"/report").json()["job_id"],ticket["job_id"])
        job = self.store.claim()
        rotated = self.cfg.model_copy(update={"sarvam":self.cfg.sarvam.model_copy(update={"account_ref":"second-profile"})})
        def unexpected(_):
            self.fail("Rotated account must not process a pending report")
        process(Store(rotated),job,unexpected)
        self.assertEqual(self.api.get(url+"/report").json()["error"],"account_changed")
        self.reject_quote = False
        self.api.post(url+"/report").raise_for_status()
        self.assertEqual(self.work(ticket)["state"],"succeeded")

    def test_interrupted_feedback_reuses_confirmed_chunks_and_respects_deletion(self):
        self.setup_mode(False)
        url, session = self.start(self.create())
        answer = ("I tested the query by checking the clinic schedule against each row. " * 38).strip()
        self.api.post(url+"/finish", headers=key(), json={
            "question_id":session["turns"][0]["id"], "confirmed_text":answer}).raise_for_status()
        ticket = self.api.get(url+"/report").json()
        limits = self.cfg.limits.model_copy(update={"chat_input_token_budget":2450})
        self.store = Store(self.cfg.model_copy(update={"limits":limits}))
        original = self.transport

        def disconnect(request):
            name = json.loads(request.content)["response_format"]["json_schema"]["name"]
            if name == "feedback_priorities":
                raise SystemExit("Simulated worker shutdown")
            return original(request)

        with patch.object(self,"transport",side_effect=disconnect), self.assertRaises(SystemExit):
            self.work(ticket)
        chunks = [fields["answer"] for name,fields in self.seen if name=="answer_feedback"]
        self.assertGreater(len(chunks),1)
        self.assertEqual("".join(chunks),answer)
        with self.store.transaction(write=True) as db:
            db.execute("UPDATE jobs SET expires=0 WHERE id=?",(ticket["job_id"],))
        self.assertEqual(self.work(ticket)["error"],"feedback_request_uncertain")
        self.assertEqual(self.api.post(url+"/report").json()["job_id"],ticket["job_id"])
        self.assertEqual(self.work(ticket)["state"],"succeeded")
        self.assertEqual([fields["answer"] for name,fields in self.seen if name=="answer_feedback"],chunks)

        url, session = self.start(self.create())
        self.api.post(url+"/finish",headers=key(),json={
            "question_id":session["turns"][0]["id"],"confirmed_text":"I tested it."}).raise_for_status()
        running = self.store.claim()
        self.api.delete(url).raise_for_status()
        self.assertFalse(self.store.finish(running,{"unexpected":"late result"}))
        self.assertEqual(self.api.get(API+"/jobs/"+running.id).status_code,404)
