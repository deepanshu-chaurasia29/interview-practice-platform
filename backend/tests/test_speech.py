import io
import struct
import wave

import httpx

from prepbit.providers import Transcript
from prepbit.speech import analyze, inspect_wav
from prepbit.speech_evaluation import evaluate
from prepbit.store import Store
from test_interviews import API, InterviewFixture, key


def recording(seconds, *, channels=1, silence=False):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setparams((channels, 2, 8000, 0, "NONE", "NONE"))
        wav.writeframes(struct.pack("<h", 0 if silence else 1000) * round(8000 * seconds * channels))
    return buf.getvalue()


def response_words():
    return {"transcript":"Um, I like SQL. You know, uh, joins.",
            "words":[{"text":w,"start":s,"end":e} for w,s,e in [
                ("Um",.1,.2),("I",.2,.3),("like",.35,.5),("SQL",.5,.9),
                ("You",1.6,1.7),("know",1.7,1.8),("uh",1.9,2.1),("joins",2.3,2.8)]]}


class Speech(InterviewFixture):
    def setup_session(self, local=False):
        self.setup_mode(local)
        self.url, session = self.start(self.create())
        self.qid, self.next_id = [q["id"] for q in session["turns"]][:2]
        self.path = f"{API}/questions/{self.qid}"
        self.calls = []
        self.payload = response_words()
        self.polls = 0

    def transport(self, request):
        if request.url.path.endswith("/chat/completions"):
            return super().transport(request)
        path = request.url.path
        self.calls.append(path)
        if path == "/speech-to-text":
            for field in (b"verbatim", b"word", b"answer.wav", self.cfg.sarvam.speech_model.encode()):
                self.assertIn(field, request.content)
            return httpx.Response(200,json=self.payload)
        if request.url.host == "assets.invalid":
            self.assertNotIn("api-subscription-key",request.headers)
            if request.method == "PUT":
                self.assertEqual(request.headers["x-ms-blob-type"],"BlockBlob")
                self.assertTrue(request.content.startswith(b"RIFF"))
                return httpx.Response(201)
            return httpx.Response(200,json=self.payload)
        self.assertIn("api-subscription-key",request.headers)
        if path.endswith("/v1"):
            self.assertIn(b'"timestamp_granularity":"word"', request.content)
            result = {"job_id":"remote-test"}
        elif path.endswith("upload-files"):
            result = {"upload_urls":{"answer.wav":{"file_url":"https://assets.invalid/input"}},
                      "storage_container_type":"Azure_V1"}
        elif path.endswith("/start"):
            result = {"job_state":"Running"}
        elif path.endswith("/status"):
            self.polls += 1
            result = {"job_state":"Running"} if self.polls == 1 else {"job_state":"Completed",
                "job_details":[{"outputs":[{"file_name":"0.json"}]}]}
        else:
            self.assertTrue(path.endswith("download-files"))
            result = {"download_urls":{"0.json":{"file_url":"https://assets.invalid/output"}}}
        return httpx.Response(200,json=result)

    def upload(self, data, qid=None, headers=None):
        return self.api.post(f"{API}/questions/{qid or self.qid}/takes",content=data,
                             headers={"Content-Type":"audio/wav",**(headers or key())})

    def test_rest_correction_isolation_and_raw_cleanup(self):
        self.setup_session()
        data, headers = recording(3), key()
        reply = self.upload(data,headers=headers)
        self.assertEqual(reply.status_code,202,reply.text)
        ticket = reply.json()
        self.assertEqual(self.upload(data,headers=headers).json(),ticket)
        self.assertEqual(self.upload(recording(4),headers=headers).status_code,409)
        self.assertEqual(self.upload(data,self.next_id).status_code,409)
        self.assertEqual(self.work(ticket)["state"],"succeeded")
        take = ticket["resource_id"]
        result = self.api.get(f"{API}/takes/{take}").json()["result"]
        self.assertEqual(result["transcript"],self.payload["transcript"])
        self.assertEqual([e["kind"] for e in result["events"]],["filler","gap","phrase","filler"])
        self.assertEqual(result["events"][1]["start"],.9)
        self.assertIsNone(result["score"])
        other = self.browser()
        for path in ("/takes/","/jobs/"):
            self.assertEqual(other.get(API+path+take).status_code,404)
        self.assertEqual(self.api.get(self.url).json()["turns"][0]["latest_take"],take)
        body = {"mode":"spoken","take_id":take,"confirmed_text":"I like SQL joins."}
        saved = self.api.put(self.path+"/answer",json=body,headers=key()).json()["turns"][0]
        self.assertEqual((saved["answer"],saved["delivery"]["timing"]),("I like SQL joins.","candidates"))
        self.assertEqual(self.api.put(f"{API}/questions/{self.next_id}/answer",json=body,headers=key()).status_code,409)
        with self.store.transaction() as db:
            self.assertIsNone(db.execute("SELECT wav FROM takes WHERE id=?", (take,)).fetchone()[0])

    def test_thirty_seconds_uses_batch_and_reuses_handle_after_restart(self):
        self.setup_session()
        ticket = self.upload(recording(30)).json()
        for expected in ("queued","queued","succeeded"):
            self.assertEqual(self.work(ticket)["state"],expected)
            self.store = Store(self.cfg)
            with self.store.transaction(write=True) as db:
                db.execute("UPDATE jobs SET available=0 WHERE id=?", (ticket["job_id"],))
        self.assertEqual(self.calls.count("/speech-to-text/job/v1"),1)
        self.assertEqual(self.calls.count("/speech-to-text/job/v1/remote-test/start"),1)
        self.assertEqual(self.calls.count("/input"),1)
        result = self.api.get(API+"/takes/"+ticket["resource_id"]).json()["result"]
        self.assertEqual(result["duration"],30)
        self.assertEqual(result["words"],self.payload["words"])

    def test_local_manual_take_early_finish_and_typed_fallback(self):
        self.setup_session(True)
        ticket = self.upload(recording(2)).json()
        self.assertEqual(self.work(ticket)["state"],"succeeded")
        take = ticket["resource_id"]
        self.assertEqual(self.api.get(API+"/takes/"+take).json()["result"]["reason"],"local_manual")
        saved = self.api.post(self.url+"/finish",json={"question_id":self.qid,"take_id":take,
                              "confirmed_text":"Manually transcribed answer."},headers=key()).json()
        self.assertEqual(saved["turns"][0]["take_id"],take)
        self.assertEqual(saved["turns"][0]["delivery"]["timing"],"unmeasured")
        self.assertEqual(self.calls,[])
        self.assertEqual(self.upload(recording(2)).status_code,409)

    def test_invalid_wav_silence_and_unusable_timings(self):
        self.setup_session()
        for raw in (b"not WAV",recording(1,channels=2),recording(1)[:-300],recording(0)):
            self.assertEqual(self.upload(raw).status_code,422)
        ticket = self.upload(recording(2,silence=True)).json()
        self.assertEqual(self.work(ticket)["state"],"succeeded")
        self.assertEqual(self.calls,[])
        self.assertEqual(self.api.get(API+"/takes/"+ticket["job_id"]).json()["result"]["reason"],"no_speech")
        for words in (None, [], [{"text":"um","start":-1,"end":1}],
                      [{"text":"um","start":0,"end":6}], [{"text":"other","start":0,"end":1}]):
            result = analyze(Transcript.from_speech({"transcript":"um","words":words}),3)
            self.assertEqual((result["transcript"], result["timing"], result["events"]),("um","unmeasured",[]))
        self.assertAlmostEqual(inspect_wav(recording(29.99),30)[0],29.99,places=2)

    def test_holdout_scoring_and_duplicate_events(self):
        predicted = analyze(Transcript.from_speech(response_words()),3)
        reference = {"transcript":predicted["transcript"], "events":[*predicted["events"],predicted["events"][0]]}
        row = {"speaker":"fixture", "consented":True, "split":"holdout", "condition":"synthetic",
               "duration":3, "reference":reference, "result":predicted, "latency_ms":200}
        metrics = evaluate([row])["holdout"]
        self.assertEqual(metrics["wer"],0)
        self.assertEqual(metrics["filler"]["recall"],.6667)
        self.assertEqual(metrics["gap"]["median_boundary_error_ms"],0)
        with self.assertRaises(ValueError):
            evaluate([row,{**row,"split":"tuning"}])
