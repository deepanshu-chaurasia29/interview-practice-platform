import io
import json
import os
import tempfile
import threading
import time
import unittest
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from prepbit.api import create_app
from prepbit.providers import ProviderError, Providers
from prepbit.settings import SettingsError, TEMPLATE, load_settings
from prepbit.smoke import run_smoke
from prepbit.store import Store
from prepbit.worker import process, work


def make_profile(root, label, port):
    root.mkdir(exist_ok=True)
    values = {"listen_origin": f"http://127.0.0.1:{port}", "dev_ui_origin": f"http://127.0.0.1:{port+1}",
              "sqlite_path": str(root/"test.db"), "assets_dir": str(root/"assets"),
              "account_ref": label, "api_key": "test-sarvam-" + label, "key":"test-azure-" + label,
              "region": "region-" + label, "base_url": f"https://sarvam-{label}.invalid",
              "endpoint_template": "https://{region}.azure.invalid"}
    lines = TEMPLATE.read_text(encoding="utf-8").splitlines()
    for i, line in enumerate(lines):
        key = line.partition(" = ")[0]
        if key in values:
            lines[i] = key + " = " + json.dumps(values[key])
    path = root / "settings.toml"
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def sample_wav():
    out = io.BytesIO()
    with wave.open(out, "wb") as wav:
        wav.setparams((1, 2, 24000, 0, "NONE", "NONE"))
        wav.writeframes(bytes(48000))
    return out.getvalue()


class FakeProvider:
    def __init__(self, case, settings):
        self.case = case
        self.settings = settings
        self.calls = []
        self.audio = sample_wav()

    def handle(self, req):
        cfg = self.settings
        path = req.url.path
        self.calls.append(path)
        if req.url.host == httpx.URL(cfg.azure_speech.endpoint).host:
            self.case.assertEqual(req.headers["Ocp-Apim-Subscription-Key"], cfg.azure_speech.key.get_secret_value())
            self.case.assertNotIn("api-subscription-key", req.headers)
            if path.endswith("/voices/list"):
                result = [{"ShortName": v.voice_id} for v in cfg.azure_speech.voices.values()]
            else:
                self.case.assertEqual(path, "/cognitiveservices/v1")
                self.case.assertIn(cfg.azure_speech.audio_format, req.headers.values())
                self.case.assertTrue(any(v.voice_id.encode() in req.content for v in cfg.azure_speech.voices.values()))
                return httpx.Response(200, content=self.audio)
        else:
            self.case.assertEqual(req.url.host, httpx.URL(cfg.sarvam.base_url).host)
            self.case.assertEqual(req.headers["api-subscription-key"], cfg.sarvam.api_key.get_secret_value())
            self.case.assertNotIn("Ocp-Apim-Subscription-Key", req.headers)
            if path == "/v2/chat/completions":
                body = json.loads(req.content)
                self.case.assertEqual(body["model"], cfg.sarvam.chat_model)
                self.case.assertTrue(body["response_format"]["json_schema"]["strict"])
                result = {"choices":[{"message":{"content":'{"question":"How did you test the API?"}'}}],
                          "usage":{"prompt_tokens":13,"completion_tokens":8}}
            elif path == "/speech-to-text":
                for item in ("verbatim", "timestamp_granularity", "word", cfg.sarvam.speech_model):
                    self.case.assertIn(item.encode(), req.content)
                result = {"transcript":"Hello", "words":[{"text":"Hello","start":0.1,"end":0.4}]}
            elif path == "/doc-ai/v1/job/parse":
                self.case.assertIn(b"%PDF", req.content)
                self.case.assertIn("Idempotency-Key", req.headers)
                result = {"job_id":"sample"}
            elif path == "/doc-ai/v1/job/sample/status":
                result = {"status":"completed"}
            elif path == "/doc-ai/v1/job/sample/results":
                result = {"pages":[{"blocks":[{"text":"RESUME"}]}]}
            else:
                self.case.fail("unexpected request " + path)
        return httpx.Response(200, json=result)

    def client(self, settings):
        return Providers(settings, httpx.MockTransport(self.handle))


class Foundation(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.profile = make_profile(self.root/"a", "a", 14000)
        env = patch.dict(os.environ, {"PREPBIT_SETTINGS_FILE":str(self.profile)})
        env.start()
        self.addCleanup(env.stop)
        self.cfg = load_settings()

    def test_profiles_and_public_api(self):
        for label, port in (("a",14000), ("b",15000)):
            path = make_profile(self.root/label, label, port)
            with patch.dict(os.environ, {"PREPBIT_SETTINGS_FILE":str(path)}):
                cfg = load_settings()
                self.assertEqual(cfg.server.listen_origin, f"http://127.0.0.1:{port}")
                fake = FakeProvider(self, cfg)
                logs = []
                with TestClient(create_app(), base_url=cfg.server.listen_origin) as api:
                    self.assertEqual(api.get("/api/v1/health").status_code, 200)
                    self.assertEqual(api.get("/api/v1/ready").status_code, 503)
                    self.assertEqual(api.get("/api/v1/voices/phoebe/sample").status_code, 503)
                    run_smoke(cfg, provider_factory=fake.client, report=logs.append)
                    count = len(fake.calls)
                    voices = api.get("/api/v1/voices").json()
                    for v in voices["voices"]:
                        self.assertEqual(api.get(v["sample_url"]).content, fake.audio)
                    self.assertEqual(len(fake.calls), count)
                    self.assertEqual(fake.calls.count("/cognitiveservices/v1"), len(cfg.azure_speech.voices))
                    self.assertTrue(cfg.storage.sqlite_path.is_file())
                    self.assertEqual(len(list(cfg.storage.assets_dir.rglob("*.wav"))), len(cfg.azure_speech.voices))
                    diagnostics = json.dumps([voices, logs, api.get("/api/v1/ready").json()])
                    for private in (cfg.azure_speech.key.get_secret_value(), cfg.sarvam.api_key.get_secret_value(),
                                    str(cfg.storage.sqlite_path),cfg.azure_speech.endpoint):
                        self.assertNotIn(private, diagnostics)

    def test_azure_region_display_name(self):
        self.profile.write_text(self.profile.read_text().replace("region-a", "Central India"))
        speech = load_settings().azure_speech
        self.assertEqual(speech.region, "centralindia")
        self.assertEqual(speech.endpoint, "https://centralindia.azure.invalid")

    def test_reject_invalid_settings_without_values(self):
        original = self.profile.read_text()
        for old, new, field in [('test-sarvam-a','','sarvam.api_key'),
                                ('region-a','invalid:secret','azure_speech.region'),
                                ('http://127.0.0.1:14000','http://remote.invalid:14000','server.listen_origin')]:
            self.profile.write_text(original.replace(old,new))
            with self.assertRaises(SettingsError) as err:
                load_settings()
            self.assertIn(field, str(err.exception))
            self.assertNotIn("secret", str(err.exception))
            self.assertNotIn("test-azure-a", str(err.exception))

    def test_local_start_ignores_credentials_and_blocks_provider_calls(self):
        self.profile.write_text(self.profile.read_text().replace("test-sarvam-a", "").replace("test-azure-a", ""))
        settings = load_settings(local_only=True)
        client = Providers(settings, httpx.MockTransport(lambda req: self.fail("unexpected network request")))
        try:
            with self.assertRaisesRegex(ProviderError, "disabled_in_local_mode"):
                client.voice_catalog()
            with self.assertRaisesRegex(ProviderError, "disabled_in_local_mode"):
                client.question("sample")
        finally:
            client.close()

    def test_migrations_and_exclusive_claim(self):
        store = Store(self.cfg)
        store.migrate()
        store.migrate()
        job_id = store.enqueue("storage_probe")
        with ThreadPoolExecutor(4) as pool:
            claims = [c for c in pool.map(lambda _: store.claim(), range(4)) if c]
        self.assertEqual(len(claims), 1)
        with store.transaction(write=True) as db:
            db.execute("UPDATE jobs SET expires=0 WHERE id=?", (job_id,))
        second = store.claim()
        self.assertFalse(store.finish(claims[0], {"stale":True}))
        process(store, second)
        self.assertEqual(store.status(job_id), {"state":"succeeded","attempts":2,"error":None,"result":{"storage":True}})

    def test_retry_limit_and_account_rotation(self):
        store = Store(self.cfg)
        store.migrate()
        job_id = store.enqueue("voice_catalog", "old-account")
        process(store, store.claim())
        self.assertEqual(store.status(job_id)["error"], "account_changed")
        job_id = store.enqueue("storage_probe")
        for _ in range(self.cfg.limits.max_job_attempts):
            self.assertIsNotNone(store.claim())
            with store.transaction(write=True) as db:
                db.execute("UPDATE jobs SET expires=0 WHERE id=?", (job_id,))
        self.assertIsNone(store.claim())
        self.assertEqual(store.status(job_id)["state"], "failed")

    def test_running_worker_and_readiness(self):
        store = Store(self.cfg)
        store.migrate()
        job_id = store.enqueue("storage_probe")
        stop = threading.Event()
        thread = threading.Thread(target=work, args=(self.cfg,stop))
        thread.start()
        try:
            with TestClient(create_app(), base_url=self.cfg.server.listen_origin) as api:
                deadline = time.monotonic()+5
                while store.status(job_id)["state"] != "succeeded" and time.monotonic() < deadline:
                    time.sleep(.03)
                self.assertEqual(store.status(job_id)["state"], "succeeded")
                self.assertEqual(api.get("/api/v1/ready").status_code, 200)
        finally:
            stop.set()
            thread.join(5)
        self.assertFalse(store.worker_ready())

    def test_provider_errors_are_sanitized(self):
        client = Providers(self.cfg, httpx.MockTransport(lambda request:
            httpx.Response(401, text="private-secret-provider-error")))
        try:
            with self.assertRaisesRegex(ProviderError, "^azure_http_401$"):
                client.voice_catalog()
        finally:
            client.close()
