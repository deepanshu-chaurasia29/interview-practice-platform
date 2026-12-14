import sqlite3
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .settings import load_settings
from .resume_api import install as install_resume_routes
from .smoke import preview_path
from .store import Store


def create_app(settings=None):
    settings = settings or load_settings()
    store = Store(settings)

    @asynccontextmanager
    async def lifespan(app):
        store.migrate()
        yield

    app = FastAPI(title="Prepbit", lifespan=lifespan)
    install_resume_routes(app, store)
    hosts = {urlsplit(origin).hostname for origin in (settings.server.listen_origin, settings.server.dev_ui_origin)}
    # Both origins have been validated as loopback; TestClient can use either host.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(hosts))

    @app.get("/api/v1/health")
    def health():
        return {"status": "ok"}

    @app.get("/api/v1/ready")
    def ready():
        try:
            worker = store.worker_ready()
        except sqlite3.Error:
            return JSONResponse({"status": "unavailable", "component": "database"}, 503)
        if not worker:
            return JSONResponse({"status": "unavailable", "component": "worker"}, 503)
        return {"status": "ready"}

    @app.get("/api/v1/voices")
    def voices():
        return {"default": settings.azure_speech.default_voice, "voices": [
            {"id": alias, "label": voice.label, "locale": voice.locale,
             "sample_url": f"/api/v1/voices/{alias}/sample" if preview_path(settings, alias).is_file() else None}
            for alias, voice in settings.azure_speech.voices.items()]}

    @app.get("/api/v1/voices/{alias}/sample")
    def sample(alias: str):
        if alias not in settings.azure_speech.voices:
            raise HTTPException(404, "Unknown voice")
        path = preview_path(settings, alias)
        if not path.is_file():
            raise HTTPException(503, "Voice preview has not been prepared")
        return FileResponse(path, media_type="audio/wav", headers={"Cache-Control": "no-cache"})

    return app
