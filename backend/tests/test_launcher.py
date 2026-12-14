import os
import secrets
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from prepbit.__main__ import BACKEND, launch
from prepbit.settings import load_settings
from prepbit.store import Store
from test_foundation import make_profile


def port_pair():
    for _ in range(100):
        with socket.socket() as first, socket.socket() as second:
            # Keep the short gap before child startup outside Windows' ephemeral range.
            port = 20000 + secrets.randbelow(16000)
            try:
                if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                    for sock in (first, second):
                        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                first.bind(("127.0.0.1", port))
                second.bind(("127.0.0.1", port + 1))
                return port
            except (OSError, OverflowError):
                continue
    raise RuntimeError("No available development port pair")


@unittest.skipUnless(shutil.which("node") and (BACKEND.parent/"frontend/node_modules/vite/bin/vite.js").is_file(),
                     "Full-stack check requires the frontend dependencies")
class LauncherCheck(unittest.TestCase):
    def test_real_proxy_worker_and_settings_switch(self):
        with tempfile.TemporaryDirectory() as tmp:
            for label in ("launcher-a", "launcher-b", "built-studio"):
                built = label == "built-studio"
                if built and not (BACKEND.parent/"frontend/dist/index.html").is_file():
                    continue
                path = make_profile(Path(tmp)/label, label, port_pair())
                local_only = label != "launcher-a"
                if local_only:
                    profile = path.read_text(encoding="utf-8")
                    path.write_text(profile.replace("test-sarvam-" + label, "").replace("test-azure-" + label, ""), encoding="utf-8")
                with patch.dict(os.environ, {"PREPBIT_SETTINGS_FILE": str(path),
                                             "PREPBIT_VITE_CACHE_DIR": str(path.parent / "vite-cache")}):
                    settings = load_settings(local_only=local_only)
                    store = Store(settings)
                    store.migrate()
                    job_id = store.enqueue("storage_probe")
                    children = []
                    started = threading.Event()
                    spawn = subprocess.Popen
                    result = []

                    log_path = Path(tmp) / (label + ".log")

                    def capture(args, **kwargs):
                        with log_path.open("ab") as log:
                            child = spawn(args, stdout=log, stderr=log, **kwargs)
                        children.append(child)
                        if len(children) == (2 if built else 3):
                            started.set()
                        return child

                    with patch("prepbit.__main__.subprocess.Popen", side_effect=capture):
                        thread = threading.Thread(target=lambda: result.append(launch(settings, built=built)))
                        thread.start()
                        try:
                            self.assertTrue(started.wait(10))
                            with httpx.Client(base_url=settings.server.listen_origin if built else settings.server.dev_ui_origin, trust_env=False, timeout=2) as browser:
                                deadline = time.monotonic() + 20
                                while time.monotonic() < deadline:
                                    self.assertTrue(all(child.poll() is None for child in children), "Dev child exited during startup")
                                    try:
                                        if browser.get("/api/v1/ready").status_code == 200:
                                            break
                                    except httpx.RequestError:
                                        pass
                                    time.sleep(.15)
                                self.assertEqual(browser.get("/api/v1/ready").json(), {"status":"ready"})
                                self.assertIn("Prepbit", browser.get("/").text)
                                if built:
                                    page = browser.get("/").text
                                    script = page.split('src="/assets/',1)[1].split('"',1)[0]
                                    self.assertEqual(browser.get("/assets/"+script).status_code,200)
                                public = browser.get("/api/v1/voices").text
                                self.assertIn("Serena", public)
                                self.assertIn("Phoebe", public)
                                self.assertIn("Adam", public)
                                self.assertNotIn(settings.sarvam.api_key.get_secret_value(), public)
                                self.assertEqual(store.status(job_id)["state"], "succeeded")
                        finally:
                            if children:
                                children[-1].terminate()
                            thread.join(10)
                        self.assertEqual(result, [1])  # An exited child stops the whole dev stack.
                        self.assertTrue(all(child.poll() is not None for child in children))
                        logs = log_path.read_bytes()
                        for prefix in ("test-sarvam-", "test-azure-"):
                            self.assertNotIn((prefix + label).encode(), logs)
