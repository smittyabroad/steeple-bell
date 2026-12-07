from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request

from ..audio.base import PlaybackManager, Priority
from ..audio.device_monitor import DeviceMonitor
from ..auth import get_db, require_user
from ..db import Database, get_all_settings, set_setting
from ..models import SettingsUpdate

router = APIRouter(prefix="/api", tags=["settings"], dependencies=[Depends(require_user)])


def _playback(request: Request) -> PlaybackManager:
    return request.app.state.playback


def _monitor(request: Request) -> DeviceMonitor:
    return request.app.state.device_monitor


@router.get("/settings")
def get_settings(db: Database = Depends(get_db)) -> dict[str, Any]:
    with db.session() as conn:
        s = get_all_settings(conn)
    return {
        "master_volume": int(s.get("master_volume", "80") or "80"),
        "master_mute": s.get("master_mute", "false") == "true",
        "mute_until": s.get("mute_until", ""),
        "audio_device": s.get("audio_device", "auto"),
        "fiio_vid": s.get("fiio_vid", "2972"),
        "preroll_ms": int(s.get("preroll_ms", "750") or "750"),
        "tail_ms": int(s.get("tail_ms", "500") or "500"),
        "keepalive_enabled": s.get("keepalive_enabled", "false") == "true",
        "default_soundfont_id": s.get("default_soundfont_id", ""),
        "timezone": s.get("timezone", "local"),
        "liturgical_tradition": s.get("liturgical_tradition", "episcopal"),
        "midi_bell_remap": s.get("midi_bell_remap", "true") == "true",
    }


@router.put("/settings")
async def update_settings(
    body: SettingsUpdate,
    db: Database = Depends(get_db),
    monitor: DeviceMonitor = Depends(_monitor),
) -> dict[str, Any]:
    updates = body.model_dump(exclude_none=True)
    with db.session() as conn:
        for k, v in updates.items():
            if isinstance(v, bool):
                set_setting(conn, k, "true" if v else "false")
            else:
                set_setting(conn, k, str(v))
    await monitor.refresh_once()
    return get_settings(db)


@router.get("/audio/devices")
async def get_audio_devices(monitor: DeviceMonitor = Depends(_monitor)) -> dict[str, Any]:
    devices, fiio = await monitor.refresh_once()
    return {
        "devices": [d.to_dict() for d in devices],
        "fiio": fiio.to_dict() if fiio else None,
    }


@router.post("/audio/test")
async def play_test_bell(
    db: Database = Depends(get_db),
    playback: PlaybackManager = Depends(_playback),
) -> dict[str, Any]:
    with db.session() as conn:
        row = conn.execute(
            "SELECT id FROM media_items WHERE filename = 'test_bell.wav' LIMIT 1"
        ).fetchone()
        if not row:
            row = conn.execute("SELECT id FROM media_items WHERE kind = 'audio' LIMIT 1").fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="No test bell media available")
    started = await playback.play_media(
        media_id=row["id"],
        source="test",
        priority=Priority.MANUAL,
        event_type="test",
    )
    return {"started": started}


@router.get("/logs")
def get_logs(
    limit: int = 100,
    status_filter: str | None = None,
    db: Database = Depends(get_db),
) -> list[dict[str, Any]]:
    capped = max(1, min(500, limit))
    with db.session() as conn:
        if status_filter:
            rows = conn.execute(
                "SELECT * FROM activity_log WHERE status = ? ORDER BY id DESC LIMIT ?",
                (status_filter, capped),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM activity_log ORDER BY id DESC LIMIT ?",
                (capped,),
            ).fetchall()
    return [dict(r) for r in rows]
