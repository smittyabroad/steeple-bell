from __future__ import annotations

import asyncio
import mimetypes
import re
import secrets
import shutil
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse

from ..audio.base import PlaybackManager
from ..audio.linux_alsa import DEFAULT_LINUX_SOUNDFONT
from ..audio.synth import (
    detect_bell_program,
    detect_sf2_key_range,
    remap_midi_to_bells,
    render_midi_to_wav,
    write_simple_midi,
)
from ..auth import get_config, get_db, require_user
from ..config import Config
from ..db import Database, get_all_settings, utc_now_iso
from ..models import MediaUpdateIn, PlaylistIn

router = APIRouter(prefix="/api", tags=["library"], dependencies=[Depends(require_user)])

AUDIO_EXTS = {".wav", ".mp3", ".flac", ".ogg", ".m4a", ".aac"}
MIDI_EXTS = {".mid", ".midi"}
SF_EXTS = {".sf2"}


def _playback(request: Request) -> PlaybackManager:
    return request.app.state.playback


@router.get("/library")
def list_library(db: Database = Depends(get_db)) -> list[dict[str, Any]]:
    with db.session() as conn:
        rows = conn.execute("SELECT * FROM media_items ORDER BY is_builtin DESC, id DESC").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["is_builtin"] = bool(d["is_builtin"])
        out.append(d)
    return out


@router.post("/library/upload")
async def upload_media(
    file: UploadFile = File(...),
    name: str = Form(default=""),
    category: str = Form(default="Other"),
    db: Database = Depends(get_db),
    config: Config = Depends(get_config),
    playback: PlaybackManager = Depends(_playback),
) -> dict[str, Any]:
    orig_name = Path(file.filename or "upload.wav").name
    ext = Path(orig_name).suffix.lower()
    if ext in AUDIO_EXTS:
        kind = "audio"
    elif ext in MIDI_EXTS:
        kind = "midi"
    elif ext in SF_EXTS:
        kind = "soundfont"
    else:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file extension '{ext}'. Allowed: audio ({', '.join(sorted(AUDIO_EXTS))}), MIDI (.mid/.midi), or SoundFont (.sf2).",
        )

    safe_stem = re.sub(r"[^a-zA-Z0-9_-]+", "_", Path(orig_name).stem).strip("_") or "bell"
    stored_name = f"{safe_stem}_{secrets.token_hex(4)}{ext}"
    dst_path = config.media_dir / stored_name
    content = await file.read()
    dst_path.write_bytes(content)

    try:
        duration = await playback.backend.probe_duration(dst_path, kind)
    except Exception:
        duration = 0.0

    display_name = name.strip() or Path(orig_name).stem
    with db.session() as conn:
        cur = conn.execute(
            """
            INSERT INTO media_items (name, filename, kind, category, duration_sec, is_builtin, created_at)
            VALUES (?, ?, ?, ?, ?, 0, ?)
            """,
            (display_name, stored_name, kind, category.strip() or "Other", duration, utc_now_iso()),
        )
        row = conn.execute("SELECT * FROM media_items WHERE id = ?", (cur.lastrowid,)).fetchone()
    d = dict(row)
    d["is_builtin"] = bool(d["is_builtin"])
    return d


def clean_download_filename(name: str, stored_filename: str) -> str:
    ext = Path(stored_filename).suffix.lower()
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "-", name)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    if len(cleaned) > 120:
        cleaned = cleaned[:120].rstrip(" .")
    if not cleaned or cleaned in {".", ".."}:
        fallback = Path(stored_filename).stem.replace("_", "-").strip(" .")
        cleaned = fallback if fallback and fallback not in {".", ".."} else "track"
    return f"{cleaned}{ext}"


@router.get("/library/{media_id}/stream")
def stream_media(
    media_id: int,
    db: Database = Depends(get_db),
    playback: PlaybackManager = Depends(_playback),
) -> FileResponse:
    with db.session() as conn:
        row = conn.execute("SELECT * FROM media_items WHERE id = ?", (media_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Media item not found")
    path = playback.resolve_media_path(row)
    if not path.exists():
        raise HTTPException(status_code=404, detail="Media file missing on disk")
    media_type, _ = mimetypes.guess_type(str(path))
    return FileResponse(path, media_type=media_type or "application/octet-stream", filename=row["filename"])


@router.get("/library/{media_id}/download")
def download_media(
    media_id: int,
    db: Database = Depends(get_db),
    playback: PlaybackManager = Depends(_playback),
) -> FileResponse:
    with db.session() as conn:
        row = conn.execute("SELECT * FROM media_items WHERE id = ?", (media_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Media item not found")
    path = playback.resolve_media_path(row)
    if not path.exists():
        raise HTTPException(status_code=404, detail="Media file missing on disk")
    ext = path.suffix.lower()
    if ext == ".wav":
        media_type = "audio/wav"
    elif ext in {".mid", ".midi"}:
        media_type = "audio/midi"
    else:
        guessed, _ = mimetypes.guess_type(str(path))
        media_type = guessed or "application/octet-stream"
    return FileResponse(
        path,
        media_type=media_type,
        filename=clean_download_filename(row["name"], row["filename"]),
    )


# Opening of Joy to the World, short enough to compare bell voices.
_SCORE_SOUND_NOTES = [
    (0.0, 76, 100),
    (0.5, 74, 92),
    (1.0, 72, 96),
    (1.5, 71, 88),
    (2.0, 69, 94),
    (2.5, 67, 90),
    (3.15, 65, 88),
    (3.65, 64, 100),
]


@router.get("/score-sounds/{soundfont_id}/sample")
async def score_sound_sample(
    soundfont_id: int,
    db: Database = Depends(get_db),
    config: Config = Depends(get_config),
    playback: PlaybackManager = Depends(_playback),
) -> FileResponse:
    with db.session() as conn:
        sf_row = conn.execute(
            "SELECT filename, is_builtin FROM media_items WHERE id = ? AND kind = 'soundfont'",
            (soundfont_id,),
        ).fetchone()
    if not sf_row:
        raise HTTPException(status_code=404, detail="SoundFont not found")
    sf_path = playback.resolve_media_path(sf_row)
    if not sf_path.exists():
        raise HTTPException(status_code=404, detail="SoundFont file missing on disk")

    config.preview_cache_dir.mkdir(parents=True, exist_ok=True)
    cache_wav = config.preview_cache_dir / f"score_sound_{soundfont_id}_{sf_path.stat().st_mtime_ns}.wav"
    if not cache_wav.exists():
        phrase_mid = cache_wav.with_suffix(".phrase.mid")
        remapped_mid = cache_wav.with_suffix(".bell.mid")
        tmp_wav = cache_wav.with_suffix(".tmp.wav")
        try:
            await asyncio.to_thread(write_simple_midi, phrase_mid, _SCORE_SOUND_NOTES, 96)
            prog = detect_bell_program(sf_path)
            key_range = detect_sf2_key_range(sf_path)
            await asyncio.to_thread(remap_midi_to_bells, phrase_mid, remapped_mid, prog, key_range)
            fluidsynth = shutil.which("fluidsynth")
            rendered = False
            if fluidsynth:
                proc = await asyncio.create_subprocess_exec(
                    fluidsynth,
                    "-ni",
                    "-g",
                    "0.5",
                    "-F",
                    str(tmp_wav),
                    "-r",
                    "44100",
                    str(sf_path),
                    str(remapped_mid),
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.PIPE,
                )
                await proc.communicate()
                rendered = proc.returncode == 0 and tmp_wav.exists() and tmp_wav.stat().st_size > 44
            if not rendered:
                tmp_wav.unlink(missing_ok=True)
                await asyncio.to_thread(render_midi_to_wav, remapped_mid, tmp_wav, 95)
            tmp_wav.replace(cache_wav)
        finally:
            phrase_mid.unlink(missing_ok=True)
            remapped_mid.unlink(missing_ok=True)
            tmp_wav.unlink(missing_ok=True)
    return FileResponse(cache_wav, media_type="audio/wav", filename=f"score-sound-{soundfont_id}.wav")


@router.get("/library/{media_id}/preview")
async def preview_media(
    media_id: int,
    db: Database = Depends(get_db),
    config: Config = Depends(get_config),
    playback: PlaybackManager = Depends(_playback),
) -> FileResponse:
    with db.session() as conn:
        row = conn.execute("SELECT * FROM media_items WHERE id = ?", (media_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Media item not found")
        if row["kind"] == "soundfont":
            raise HTTPException(status_code=400, detail="SoundFonts cannot be previewed directly")

        path = playback.resolve_media_path(row)
        if not path.exists():
            raise HTTPException(status_code=404, detail="Media file missing on disk")

        if row["kind"] == "audio":
            media_type, _ = mimetypes.guess_type(str(path))
            if path.suffix.lower() == ".wav":
                media_type = "audio/wav"
            return FileResponse(path, media_type=media_type or "audio/wav", filename=row["filename"])

        settings = get_all_settings(conn)
        sf_id = settings.get("default_soundfont_id", "")
        sf_path: Path | None = None
        sf_tag = "builtin"
        if sf_id.isdigit():
            sf_row = conn.execute(
                "SELECT filename, is_builtin FROM media_items WHERE id = ? AND kind = 'soundfont'",
                (int(sf_id),),
            ).fetchone()
            if sf_row:
                cand = playback.resolve_media_path(sf_row)
                if cand.exists():
                    sf_path = cand
                    sf_tag = f"sf{sf_id}"
        if sf_path is None and DEFAULT_LINUX_SOUNDFONT.exists():
            sf_path = DEFAULT_LINUX_SOUNDFONT
            sf_tag = "sysgm"
        bell_remap = settings.get("midi_bell_remap", "true") == "true"

    config.preview_cache_dir.mkdir(parents=True, exist_ok=True)
    mtime_ns = path.stat().st_mtime_ns
    remap_tag = "bell" if bell_remap else "orig"
    cache_wav = config.preview_cache_dir / f"midi_{media_id}_{mtime_ns}_{sf_tag}_{remap_tag}.wav"

    if not cache_wav.exists():
        tmp_wav = cache_wav.with_suffix(".tmp.wav")
        tmp_midi: Path | None = None
        render_midi_path = path
        if bell_remap:
            prog = detect_bell_program(sf_path)
            key_range = detect_sf2_key_range(sf_path)
            tmp_midi = cache_wav.with_suffix(".tmp.mid")
            await asyncio.to_thread(remap_midi_to_bells, path, tmp_midi, prog, key_range)
            render_midi_path = tmp_midi
        rendered = False
        try:
            fluidsynth = shutil.which("fluidsynth")
            if fluidsynth and sf_path and sf_path.exists():
                proc = await asyncio.create_subprocess_exec(
                    fluidsynth,
                    "-ni",
                    "-g",
                    "0.45",
                    "-F",
                    str(tmp_wav),
                    "-r",
                    "44100",
                    str(sf_path),
                    str(render_midi_path),
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.PIPE,
                )
                _, _err = await proc.communicate()
                if proc.returncode == 0 and tmp_wav.exists() and tmp_wav.stat().st_size > 44:
                    rendered = True
                else:
                    tmp_wav.unlink(missing_ok=True)
            if not rendered:
                await asyncio.to_thread(render_midi_to_wav, path, tmp_wav, 95)
            tmp_wav.replace(cache_wav)
        finally:
            if tmp_midi is not None:
                tmp_midi.unlink(missing_ok=True)

    return FileResponse(cache_wav, media_type="audio/wav", filename=f"{Path(row['filename']).stem}.wav")


@router.patch("/library/{media_id}")
def update_media(
    media_id: int,
    body: MediaUpdateIn,
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    with db.session() as conn:
        row = conn.execute("SELECT * FROM media_items WHERE id = ?", (media_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Media item not found")
        new_name = body.name.strip() if body.name is not None else row["name"]
        new_cat = body.category.strip() if body.category is not None else row["category"]
        conn.execute(
            "UPDATE media_items SET name = ?, category = ? WHERE id = ?",
            (new_name, new_cat, media_id),
        )
        updated = conn.execute("SELECT * FROM media_items WHERE id = ?", (media_id,)).fetchone()
    d = dict(updated)
    d["is_builtin"] = bool(d["is_builtin"])
    return d


@router.delete("/library/{media_id}")
def delete_media(
    media_id: int,
    db: Database = Depends(get_db),
    config: Config = Depends(get_config),
    playback: PlaybackManager = Depends(_playback),
) -> dict[str, bool]:
    with db.session() as conn:
        row = conn.execute("SELECT * FROM media_items WHERE id = ?", (media_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Media item not found")
        if row["is_builtin"]:
            raise HTTPException(status_code=400, detail="Built-in bell assets cannot be deleted")
        path = playback.resolve_media_path(row)
        conn.execute("DELETE FROM media_items WHERE id = ?", (media_id,))
    path.unlink(missing_ok=True)
    if config.preview_cache_dir.exists():
        for cached in config.preview_cache_dir.glob(f"midi_{media_id}_*.wav"):
            cached.unlink(missing_ok=True)
    return {"ok": True}


@router.get("/playlists")
def list_playlists(db: Database = Depends(get_db)) -> list[dict[str, Any]]:
    with db.session() as conn:
        pls = conn.execute(
            """
            SELECT p.*, lm.name AS lead_in_media_name, lm.kind AS lead_in_kind, lm.duration_sec AS lead_in_duration_sec
            FROM playlists p
            LEFT JOIN media_items lm ON lm.id = p.lead_in_media_id
            ORDER BY p.id DESC
            """
        ).fetchall()
        result: list[dict[str, Any]] = []
        for pl in pls:
            items = conn.execute(
                """
                SELECT pi.id, pi.media_id, pi.position, pi.gap_sec, m.name AS media_name, m.kind, m.duration_sec
                FROM playlist_items pi
                JOIN media_items m ON m.id = pi.media_id
                WHERE pi.playlist_id = ?
                ORDER BY pi.position ASC, pi.id ASC
                """,
                (pl["id"],),
            ).fetchall()
            d = dict(pl)
            d["play_mode"] = d.get("play_mode") or "sequential"
            d["play_count"] = int(d.get("play_count") or 1)
            d["lead_in_gap_sec"] = float(d.get("lead_in_gap_sec") if d.get("lead_in_gap_sec") is not None else 2.0)
            d["rotation_index"] = int(d.get("rotation_index") or 0)
            d["items"] = [dict(it) for it in items]
            result.append(d)
    return result


@router.post("/playlists")
def create_playlist(body: PlaylistIn, db: Database = Depends(get_db)) -> dict[str, Any]:
    with db.session() as conn:
        cur = conn.execute(
            """
            INSERT INTO playlists (name, description, play_mode, play_count, lead_in_media_id, lead_in_gap_sec, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (body.name, body.description, body.play_mode, body.play_count, body.lead_in_media_id, body.lead_in_gap_sec, utc_now_iso()),
        )
        pl_id = cur.lastrowid
        for idx, item in enumerate(body.items):
            conn.execute(
                "INSERT INTO playlist_items (playlist_id, media_id, position, gap_sec) VALUES (?, ?, ?, ?)",
                (pl_id, item.media_id, idx, item.gap_sec),
            )
    return next(p for p in list_playlists(db) if p["id"] == pl_id)


@router.put("/playlists/{playlist_id}")
def update_playlist(playlist_id: int, body: PlaylistIn, db: Database = Depends(get_db)) -> dict[str, Any]:
    with db.session() as conn:
        existing = conn.execute("SELECT rotation_index FROM playlists WHERE id = ?", (playlist_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Playlist not found")
        rot_idx = int(existing["rotation_index"] or 0)
        if body.items:
            rot_idx = rot_idx % len(body.items)
        else:
            rot_idx = 0
        conn.execute(
            """
            UPDATE playlists
            SET name = ?, description = ?, play_mode = ?, play_count = ?, lead_in_media_id = ?, lead_in_gap_sec = ?, rotation_index = ?
            WHERE id = ?
            """,
            (body.name, body.description, body.play_mode, body.play_count, body.lead_in_media_id, body.lead_in_gap_sec, rot_idx, playlist_id),
        )
        conn.execute("DELETE FROM playlist_items WHERE playlist_id = ?", (playlist_id,))
        for idx, item in enumerate(body.items):
            conn.execute(
                "INSERT INTO playlist_items (playlist_id, media_id, position, gap_sec) VALUES (?, ?, ?, ?)",
                (playlist_id, item.media_id, idx, item.gap_sec),
            )
    return next(p for p in list_playlists(db) if p["id"] == playlist_id)


@router.delete("/playlists/{playlist_id}")
def delete_playlist(playlist_id: int, db: Database = Depends(get_db)) -> dict[str, bool]:
    with db.session() as conn:
        cur = conn.execute("DELETE FROM playlists WHERE id = ?", (playlist_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Playlist not found")
    return {"ok": True}
