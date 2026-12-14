import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

import uvicorn
from starlette.staticfiles import StaticFiles

from .api import create_app
from .interview_api import InterviewOptions, create_interview
from .resume_api import ApiError
from .providers import ProviderError
from .settings import SettingsError, TEMPLATE, load_settings, settings_path
from .smoke import run_smoke
from .store import Store
from .worker import work

BACKEND = Path(__file__).resolve().parents[1]


def initialize():
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    data = path.parent / "data"
    template = TEMPLATE.read_text(encoding="utf-8")
    for key, value in {"sqlite_path": data / "prepbit.sqlite3", "assets_dir": data / "assets"}.items():
        template = template.replace(f'{key} = ""', f'{key} = ' + json.dumps(str(value), ensure_ascii=False))
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        print("Private settings already exist. Existing values were preserved.")
        return
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        stream.write(template)
    print("Created private settings. Run dev --local for offline use. Fill account details for live integration.")


def launch(settings, built=False):
    frontend = BACKEND.parent / "frontend"
    vite = frontend / "node_modules/vite/bin/vite.js"
    node = shutil.which("node")
    if built and not (frontend / "dist/index.html").is_file():
        raise SettingsError("Build the frontend with npm run build before starting the studio")
    if not built and (not node or not vite.is_file()):
        raise SettingsError("Install the frontend dependencies before launching dev")
    ui = urlsplit(settings.server.dev_ui_origin)
    children = []
    try:
        for task in ("serve", "worker"):
            args = [sys.executable, "-m", "prepbit", task]
            if settings.local_only:
                args.append("--local")
            if built and task == "serve":
                args.append("--built")
            children.append(subprocess.Popen(args, cwd=BACKEND))
        env = os.environ.copy()
        env.pop("PREPBIT_SETTINGS_FILE", None)
        env["PREPBIT_DEV_PROXY_TARGET"] = settings.server.listen_origin
        if not built:
            children.append(subprocess.Popen([node, str(vite), "--host", ui.hostname, "--port", str(ui.port),
                                              "--strictPort"], cwd=frontend, env=env))
        print("Prepbit studio: " + (settings.server.listen_origin if built else settings.server.dev_ui_origin), flush=True)
        while all(child.poll() is None for child in children):
            time.sleep(0.3)
        return 1
    except KeyboardInterrupt:
        return 0
    finally:
        for child in reversed(children):
            if child.poll() is None:
                child.terminate()
        for child in children:
            child.wait()


def main():
    parser = argparse.ArgumentParser(prog="python -m prepbit")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init-settings")
    for name in ("check", "migrate", "serve", "worker", "dev", "studio", "probe"):
        cmd = commands.add_parser(name)
        cmd.add_argument("--local", action="store_true", help="disable provider network access")
        if name == "serve":
            cmd.add_argument("--built", action="store_true", help="serve the built frontend")
    commands.add_parser("smoke").add_argument("--live", action="store_true", required=True,
                                             help="use configured provider credits for synthetic checks")
    catalog = commands.add_parser("check-voices")
    catalog.add_argument("--live", action="store_true", required=True, help="query the regional Azure catalog")
    job = commands.add_parser("job")
    job.add_argument("id")
    job.add_argument("--local", action="store_true")
    plan = commands.add_parser("plan-interview", help="create an operator practice plan for an existing resume")
    plan.add_argument("resume_id")
    plan.add_argument("--questions", type=int, choices=[3,4,5], required=True)
    plan.add_argument("--voice", help="public voice alias (defaults to the configured interviewer)")
    plan.add_argument("--local", action="store_true")
    args = parser.parse_args()
    if args.command == "init-settings":
        initialize()
        return 0
    settings = load_settings(local_only=getattr(args, "local", False))
    store = Store(settings)
    store.migrate()
    if args.command in ("check", "migrate"):
        print("Private settings and storage ready.")
    elif args.command == "dev":
        return launch(settings)
    elif args.command == "studio":
        return launch(settings, built=True)
    elif args.command == "serve":
        url = urlsplit(settings.server.listen_origin)
        app = create_app(settings)
        if args.built:
            app.mount("/",StaticFiles(directory=BACKEND.parent / "frontend/dist",html=True),name="studio")
        uvicorn.run(app, host=url.hostname, port=url.port, access_log=False)
    elif args.command == "worker":
        work(settings)
    elif args.command == "probe":
        print(store.enqueue("storage_probe"))
    elif args.command == "plan-interview":
        with store.transaction(write=True) as db:
            row = db.execute("SELECT workspace FROM resumes WHERE id=?", (args.resume_id,)).fetchone()
            if not row:
                raise SettingsError("Unknown resume ID")
            options = InterviewOptions(resume_version_id=args.resume_id, question_count=args.questions,
                                       voice_alias=args.voice or settings.azure_speech.default_voice)
            print(json.dumps(create_interview(db, store, row["workspace"], options)))
    elif args.command == "check-voices":
        print(store.enqueue("voice_catalog", settings.azure_speech.account_ref))
    elif args.command == "job":
        result = store.status(args.id)
        if result is None:
            print("Unknown job")
            return 1
        print(json.dumps(result))
    elif args.command == "smoke":
        run_smoke(settings)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (SettingsError, ProviderError, ApiError) as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(2)
    except (OSError, sqlite3.Error):
        print("Backend storage, process or filesystem unavailable.", file=sys.stderr)
        sys.exit(2)
