from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse

from ..audio.base import PlaybackManager, Priority
from ..auth import get_db, require_user
from ..db import Database, get_all_settings, set_setting
from ..models import MuteRequest, RingMediaRequest, RingTollRequest, VolumeRequest
from ..scheduler.engine import SchedulerEngine

router = APIRouter(prefix="/api", tags=["dashboard"], dependencies=[Depends(require_user)])


def _playback(request: Request) -> PlaybackManager:
    return request.app.state.playback


def _scheduler(request: Request) -> SchedulerEngine:
    return request.app.state.scheduler


def _build_status_payload(db: Database, playback: PlaybackManager, scheduler: SchedulerEngine) -> dict[str, Any]:
    now = datetime.now()
    with db.session() as conn:
        settings = get_all_settings(conn)
        recent_logs = [
            dict(r)
            for r in conn.execute("SELECT * FROM activity_log ORDER BY id DESC LIMIT 15").fetchall()
        ]
    muted, mute_reason = scheduler.is_muted_at(now)
    profile = scheduler.get_active_profile(now)
    next_event = scheduler.get_next_event(now)
    return {
        "server_time": now.isoformat(),
        "playback": playback.state.to_dict(),
        "profile": profile,
        "next_event": next_event,
        "muted": muted,
        "mute_reason": mute_reason,
        "master_mute": settings.get("master_mute", "false") == "true",
        "mute_until": settings.get("mute_until", ""),
        "master_volume": int(settings.get("master_volume", "80") or "80"),
        "fiio": playback.fiio_device.to_dict() if playback.fiio_device else None,
        "devices": [d.to_dict() for d in playback.devices],
        "recent_logs": recent_logs,
    }


@router.get("/status")
def get_status(
    db: Database = Depends(get_db),
    playback: PlaybackManager = Depends(_playback),
    scheduler: SchedulerEngine = Depends(_scheduler),
) -> dict[str, Any]:
    return _build_status_payload(db, playback, scheduler)


@router.get("/events")
async def sse_events(playback: PlaybackManager = Depends(_playback)) -> StreamingResponse:
    return StreamingResponse(
        playback.sse_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _check_not_master_muted(db: Database) -> None:
    with db.session() as conn:
        settings = get_all_settings(conn)
        if settings.get("master_mute", "false") == "true":
            raise HTTPException(status_code=409, detail="Master mute is active. Unmute the tower before ringing.")


@router.post("/ring/media/{media_id}")
async def ring_media(
    media_id: int,
    body: RingMediaRequest | None = None,
    db: Database = Depends(get_db),
    playback: PlaybackManager = Depends(_playback),
) -> dict[str, Any]:
    _check_not_master_muted(db)
    try:
        started = await playback.play_media(
            media_id=media_id,
            source="manual",
            priority=Priority.MANUAL,
            event_type="ring",
            volume=body.volume if body else None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"started": started}


@router.post("/ring/playlist/{playlist_id}")
async def ring_playlist(
    playlist_id: int,
    body: RingMediaRequest | None = None,
    db: Database = Depends(get_db),
    playback: PlaybackManager = Depends(_playback),
) -> dict[str, Any]:
    _check_not_master_muted(db)
    try:
        started = await playback.play_playlist(
            playlist_id=playlist_id,
            source="manual",
            priority=Priority.MANUAL,
            event_type="playlist",
            volume=body.volume if body else None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"started": started}


@router.post("/ring/toll")
async def ring_toll(
    body: RingTollRequest,
    db: Database = Depends(get_db),
    playback: PlaybackManager = Depends(_playback),
) -> dict[str, Any]:
    _check_not_master_muted(db)
    try:
        started = await playback.ring_toll(
            media_id=body.media_id,
            count=body.count,
            interval_sec=body.interval_sec,
            source="manual",
            priority=Priority.MANUAL,
            event_type="toll",
            volume=body.volume,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"started": started}


@router.post("/ring/quick/{quick_id}")
async def trigger_quick_ring(
    quick_id: int,
    db: Database = Depends(get_db),
    playback: PlaybackManager = Depends(_playback),
) -> dict[str, Any]:
    _check_not_master_muted(db)
    with db.session() as conn:
        qr = conn.execute("SELECT * FROM quick_rings WHERE id = ?", (quick_id,)).fetchone()
    if not qr:
        raise HTTPException(status_code=404, detail="Quick ring not found")

    if qr["target_type"] == "toll":
        started = await playback.ring_toll(
            media_id=qr["target_id"],
            count=qr["toll_count"],
            interval_sec=float(qr["toll_interval_sec"]),
            source="quick_ring",
            priority=Priority.MANUAL,
            event_type="toll",
            volume=qr["volume"],
            title_override=qr["name"],
        )
    elif qr["target_type"] == "playlist":
        started = await playback.play_playlist(
            playlist_id=qr["target_id"],
            source="quick_ring",
            priority=Priority.MANUAL,
            event_type="playlist",
            volume=qr["volume"],
        )
    else:
        started = await playback.play_media(
            media_id=qr["target_id"],
            source="quick_ring",
            priority=Priority.MANUAL,
            event_type="ring",
            volume=qr["volume"],
        )
    return {"started": started}


@router.post("/stop")
async def stop_playback(playback: PlaybackManager = Depends(_playback)) -> dict[str, bool]:
    await playback.stop("Emergency stop triggered from Web UI")
    return {"ok": True}


@router.post("/mute")
def set_mute(
    body: MuteRequest,
    db: Database = Depends(get_db),
    playback: PlaybackManager = Depends(_playback),
) -> dict[str, Any]:
    with db.session() as conn:
        cur = get_all_settings(conn).get("master_mute", "false") == "true"
        new_muted = (not cur) if body.muted is None else body.muted
        set_setting(conn, "master_mute", "true" if new_muted else "false")
        mute_until = ""
        if new_muted and body.minutes:
            mute_until = (datetime.now() + timedelta(minutes=body.minutes)).isoformat()
        set_setting(conn, "mute_until", mute_until)

    playback.log_activity(
        "control",
        "Master Mute Enabled" if new_muted else "Master Mute Cleared",
        "manual",
        "muted" if new_muted else "unmuted",
        f"Until {mute_until}" if mute_until else "",
    )
    playback.broadcast("status_refresh", {"master_mute": new_muted, "mute_until": mute_until})
    return {"master_mute": new_muted, "mute_until": mute_until}


@router.post("/volume")
def set_volume(
    body: VolumeRequest,
    db: Database = Depends(get_db),
    playback: PlaybackManager = Depends(_playback),
) -> dict[str, int]:
    with db.session() as conn:
        set_setting(conn, "master_volume", str(body.volume))
    playback.broadcast("status_refresh", {"master_volume": body.volume})
    return {"master_volume": body.volume}
