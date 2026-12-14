import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient

from prepbit.api import create_app
from prepbit.interviews import DIRECTIONS
from prepbit.providers import Providers
from prepbit.settings import load_settings
from prepbit.store import Store
from prepbit.worker import process
from test_foundation import make_profile, sample_wav

API = "/api/v1"
LINE = "Developed a SQL report in order to track clinic scheduling delays."
SOURCE = "Experience\nClinic scheduler\n" + LINE + "\ncontact@example.org"


def key():
    return {"Idempotency-Key": uuid4().hex}


class InterviewFixture(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        path = make_profile(Path(tmp), "interviews", 14670)
        self.enterContext(patch.dict(os.environ, {"PREPBIT_SETTINGS_FILE": str(path)}))
        self.plans = []
        self.renders = []
        self.bad_plan = False
        self.azure_status = 200

    def setup_mode(self, local):
        self.cfg = load_settings(local_only=local)
        self.api = self.browser()
        self.store = Store(self.cfg)
        ticket = self.api.post(API+"/resumes", json={"text": SOURCE}, headers=key()).json()
        self.assertEqual(self.work(ticket)["state"], "succeeded")
        self.rid = ticket["resource_id"]

    def browser(self):
        client = self.enterContext(TestClient(create_app(self.cfg), base_url=self.cfg.server.listen_origin))
        client.post(API+"/workspaces")
        return client

    def transport(self, request):
        if request.headers.get("content-type") == "application/ssml+xml":
            self.renders.append(request.content)
            return httpx.Response(self.azure_status, content=sample_wav())
        payload = json.loads(request.content)
        name = payload["response_format"]["json_schema"]["name"]
        if name == "resume_scan":
            passages = json.loads(payload["messages"][1]["content"])["passages"]
            result = {key: "experience" if key == "b3" else "skip" for key in passages}
        else:
            self.assertEqual(name, "interview_plan")
            self.assertIsNone(payload["reasoning_effort"])
            self.assertLessEqual(payload["max_tokens"],660)
            supplied = json.loads(payload["messages"][1]["content"])
            self.plans.append(supplied)
            source = supplied["evidence"][0]
            schema = payload["response_format"]["json_schema"]["schema"]
            self.assertEqual(schema["required"],list(DIRECTIONS)[:supplied["count"]])
            result = {intent: {"question":DIRECTIONS[intent], "block_id":"unknown" if self.bad_plan else source["block_id"]}
                      for intent in supplied["intents"]}
        return httpx.Response(200, json={"choices":[{"message":{"content":json.dumps(result)}}]})

    def work(self, ticket):
        job = self.store.claim()
        self.assertEqual(job.id, ticket["job_id"])
        def factory(settings):
            self.assertFalse(settings.local_only, "Local interview attempted a provider call")
            return Providers(settings, httpx.MockTransport(self.transport))
        process(self.store, job, factory)
        return self.api.get(f"{API}/jobs/{job.id}").json()

    def create(self, voice="phoebe"):
        data = {"resume_version_id":self.rid, "voice_alias":voice, "target_role":"Analyst"}
        headers = key()
        reply = self.api.post(API+"/interviews", json=data, headers=headers)
        self.assertEqual(reply.status_code, 202, reply.text)
        self.assertEqual(self.api.post(API+"/interviews", json=data, headers=headers).json(), reply.json())
        return reply.json()

    def start(self, ticket):
        url = API+"/interviews/"+ticket["resource_id"]
        self.assertEqual(self.api.post(url+"/start").status_code, 409)
        self.assertEqual(self.work(ticket)["state"], "succeeded")
        data = self.api.post(url+"/start").json()
        self.assertEqual(self.api.post(url+"/start").json(), data)
        self.assertEqual(self.api.get(url).json(), data)
        return url, data


class Interviews(InterviewFixture):
    def test_local_resume_restore_turn_order_and_completion(self):
        self.setup_mode(True)
        url, data = self.start(self.create("adam"))
        self.assertEqual((data["voice_alias"], data["resume_id"], data["target_role"]), ("adam", self.rid, "Analyst"))
        self.assertEqual(len({q["intent"] for q in data["turns"]}), 3)
        for q in data["turns"]:
            self.assertIn(q["quote"], SOURCE)
            self.assertTrue(q["location"])
        paths = [f"{API}/questions/{q['id']}" for q in data["turns"]]
        other = self.browser()
        self.assertEqual(other.get(url).status_code, 404)
        answer = {"confirmed_text":"I checked the report against the weekly schedule."}
        self.assertEqual(other.put(paths[0]+"/answer",json=answer,headers=key()).status_code,404)
        self.assertEqual(self.api.put(paths[1]+"/answer",json=answer,headers=key()).status_code,409)
        self.assertEqual(self.api.get(paths[0]+"/audio").status_code,503)
        for path in paths:
            same = key()
            reply = self.api.put(path+"/answer",json=answer,headers=same)
            self.assertEqual(reply.status_code,200,reply.text)
            self.assertEqual(self.api.put(path+"/answer",json=answer,headers=same).json(), reply.json())
            self.assertEqual(self.api.put(path+"/answer",json={"confirmed_text":"Changed."},headers=same).status_code,409)
            self.assertEqual(self.api.post(url+"/start").json(), reply.json())
        self.assertEqual(reply.json()["state"], "finished")
        self.assertEqual([t["answer"] for t in reply.json()["turns"]], [answer["confirmed_text"]]*3)

    def test_early_finish_and_extended_operator_plans(self):
        self.setup_mode(True)
        for count in (4,5):
            data = {"resume_version_id":self.rid, "voice_alias":"phoebe", "question_count":count}
            self.assertEqual(self.api.post(API+"/interviews",json=data,headers=key()).status_code,422)
            self.assertEqual(self.api.post(API+"/interviews",json={**data,"plan":"paid"},headers=key()).status_code,422)
            output = subprocess.check_output([sys.executable,"-m","prepbit","plan-interview",self.rid,
                                              "--questions",str(count),"--local"], text=True)
            url, session = self.start(json.loads(output))
            self.assertEqual(len(session["turns"]), count)
            same = key()
            body = {"question_id":session["turns"][0]["id"],"confirmed_text":"My draft" if count == 5 else ""}
            reply = self.api.post(url+"/finish",json=body,headers=same).json()
            self.assertEqual(reply["state"], "finished")
            self.assertEqual(sum(q["answer"] is not None for q in reply["turns"]), int(count==5))
            self.assertEqual(self.api.post(url+"/finish",json=body,headers=same).json(),reply)

    def test_hosted_plans_preview_replay_and_speech_outage(self):
        self.setup_mode(False)
        other = self.browser()
        for alias in self.cfg.azure_speech.voices:
            url, session = self.start(self.create(alias))
            self.assertEqual(self.plans[-1]["target_role"], "Analyst")
            self.assertNotIn("contact@example.org", json.dumps(self.plans[-1]))
            turns = session["turns"]
            self.assertEqual([q["intent"] for q in turns], list(DIRECTIONS)[:3])
            self.assertTrue(all(q["quote"] == LINE for q in turns))
            preview = self.api.post(f"{API}/resumes/{self.rid}/voices/{alias}/preview").json()
            self.assertEqual(self.work(preview)["state"], "succeeded")
            path = f"{API}/questions/{turns[0]['id']}/audio"
            ticket = self.api.get(path).json()
            self.assertEqual(self.api.get(path).json(), ticket)
            self.assertEqual(self.work(ticket)["state"], "succeeded")
            renders = len(self.renders)
            for _ in range(2):
                self.assertEqual(self.api.get(path).content, sample_wav())
            self.assertIsNone(self.store.claim())
            self.assertEqual(len(self.renders), renders)
            self.assertIn(self.cfg.azure_speech.voices[alias].voice_id.encode(), self.renders[-1])
            self.assertEqual(other.get(ticket["url"]).status_code,404)
            self.assertEqual(self.api.get(f"{API}/questions/{turns[1]['id']}/audio").status_code,409)
            self.api.put(path.replace("/audio","/answer"),json={"confirmed_text":"My contribution."},headers=key())
            self.azure_status = 429
            second = f"{API}/questions/{turns[1]['id']}"
            waiting = self.api.get(second+"/audio").json()
            for _ in range(self.cfg.limits.max_job_attempts):
                status = self.work(waiting)
                if status["state"] == "queued":
                    # Advance the retry schedule without sleeping through backoff.
                    with self.store.transaction(write=True) as db:
                        db.execute("UPDATE jobs SET available=0 WHERE id=?", (waiting["job_id"],))
            self.assertEqual(status["state"],"failed")
            self.assertEqual(self.api.get(second+"/audio").status_code,503)
            self.assertEqual(self.api.put(second+"/answer",json={"confirmed_text":"Another example."},headers=key()).status_code,200)
            self.azure_status = 200
        self.assertEqual(len(self.plans), len(self.cfg.azure_speech.voices))

    def test_unsupported_citations_rejected_after_one_repair(self):
        self.setup_mode(False)
        self.bad_plan = True
        ticket = self.create()
        self.assertEqual(self.work(ticket)["error"], "invalid_interview_plan")
        self.assertEqual(len(self.plans),2)
        self.assertEqual(self.api.post(f"{API}/interviews/{ticket['resource_id']}/start").status_code,409)

    def test_interview_cites_the_accepted_sprint_three_draft(self):
        self.setup_mode(True)
        review = self.api.post(f"{API}/resumes/{self.rid}/reviews",json={"kind":"improve"},headers=key()).json()
        self.assertEqual(self.work(review)["state"],"succeeded")
        path = API+"/reviews/"+review["resource_id"]
        edit = self.api.get(path).json()["result"]["edits"][0]
        replacement = "Built a scheduling report and compared delayed appointments across teams."
        decision = {"expected_revision":0,"block_id":edit["block_id"],"before":edit["before"],
                    "status":"accepted","text":replacement}
        revision = self.api.patch(path+"/decisions",json=decision).json()["revision"]
        child = self.api.post(path+"/apply",json={"expected_revision":revision},headers=key()).json()
        self.assertEqual(self.work(child)["state"],"succeeded")
        self.rid = child["resource_id"]
        _, session = self.start(self.create())
        self.assertEqual(session["resume_id"], self.rid)
        self.assertIn(replacement, [q["quote"] for q in session["turns"]])
