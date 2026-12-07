from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .audio.base import PlaybackManager, create_audio_backend
from .audio.device_monitor import DeviceMonitor
from .audio.synth import seed_builtin_assets
from .config import Config, load_config
from .db import init_db
from .routers import auth as auth_router
from .routers import backup as backup_router
from .routers import calendar as calendar_router
from .routers import dashboard as dashboard_router
from .routers import library as library_router
from .routers import schedules as schedules_router
from .routers import settings as settings_router
from .scheduler.engine import SchedulerEngine


def create_app(config: Config | None = None, start_background: bool = True) -> FastAPI:
    cfg = config or load_config()
    db = init_db(cfg)
    seed_builtin_assets(db, cfg)

    backend = create_audio_backend()
    playback = PlaybackManager(db, cfg, backend)
    device_monitor = DeviceMonitor(db, playback)
    scheduler = SchedulerEngine(db, playback)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if start_background:
            await device_monitor.start()
            await scheduler.start()
        try:
            yield
        finally:
            if start_background:
                await scheduler.stop()
                await device_monitor.stop()
            await playback.stop("Server shutting down")

    app = FastAPI(title="eCarillon", version="0.1.0", lifespan=lifespan)
    app.state.config = cfg
    app.state.db = db
    app.state.playback = playback
    app.state.device_monitor = device_monitor
    app.state.scheduler = scheduler

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "service": "ecarillon"}

    app.include_router(auth_router.router)
    app.include_router(dashboard_router.router)
    app.include_router(schedules_router.router)
    app.include_router(calendar_router.router)
    app.include_router(library_router.router)
    app.include_router(backup_router.router)
    app.include_router(settings_router.router)

    # Serve compiled frontend SPA when available
    frontend_dist = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"
    if frontend_dist.is_dir():
        assets_dir = frontend_dist / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        def serve_spa(full_path: str) -> FileResponse:
            if full_path.startswith("api/"):
                raise HTTPException(status_code=404, detail="Not found")
            candidate = frontend_dist / full_path
            if full_path and candidate.is_file():
                return FileResponse(candidate)
            return FileResponse(frontend_dist / "index.html")

    return app


app = create_app()
