from __future__ import annotations

import asyncio
import json
import os
import re
import sqlite3
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Response
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from ..auth import get_config, get_db, require_user
from ..config import Config
from ..db import Database, get_all_settings, utc_now_iso

router = APIRouter(prefix="/api/backup", tags=["backup"], dependencies=[Depends(require_user)])

STORED_EXTS = {".mp3", ".flac", ".ogg", ".m4a", ".aac", ".sf2"}


def _sanitize_segment(text: str, fallback: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "-", text)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    if len(cleaned) > 120:
        cleaned = cleaned[:120].rstrip(" .")
    if not cleaned or cleaned in {".", ".."}:
        return fallback
    return cleaned


def _slugify_for_zip_name(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "category"


def _resolve_media_file(config: Config, row: sqlite3.Row | dict[str, Any]) -> Path:
    base = config.builtin_dir if row["is_builtin"] else config.media_dir
    return base / row["filename"]


def _unlink_quietly(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def build_schedule_backup_payload(
    conn: sqlite3.Connection,
    scope: str = "schedule",
    archive_paths: dict[int, str] | None = None,
) -> dict[str, Any]:
    media_rows = conn.execute("SELECT * FROM media_items ORDER BY id ASC").fetchall()
    media_by_id: dict[int, sqlite3.Row] = {int(r["id"]): r for r in media_rows}

    media_catalog: list[dict[str, Any]] = []
    for r in media_rows:
        mid = int(r["id"])
        entry: dict[str, Any] = {
            "id": mid,
            "name": r["name"],
            "filename": r["filename"],
            "kind": r["kind"],
            "category": r["category"],
            "duration_sec": float(r["duration_sec"] or 0.0),
            "is_builtin": bool(r["is_builtin"]),
            "created_at": r["created_at"],
        }
        if archive_paths is not None and mid in archive_paths:
            entry["archive_path"] = archive_paths[mid]
        media_catalog.append(entry)

    pl_rows = conn.execute("SELECT * FROM playlists ORDER BY id ASC").fetchall()
    playlist_by_id: dict[int, str] = {int(r["id"]): r["name"] for r in pl_rows}
    playlists: list[dict[str, Any]] = []
    for pl in pl_rows:
        pl_id = int(pl["id"])
        lead_in_id = pl["lead_in_media_id"]
        lead_in_row = media_by_id.get(int(lead_in_id)) if lead_in_id is not None else None
        item_rows = conn.execute(
            """
            SELECT pi.position, pi.media_id, pi.gap_sec
            FROM playlist_items pi
            WHERE pi.playlist_id = ?
            ORDER BY pi.position ASC, pi.id ASC
            """,
            (pl_id,),
        ).fetchall()
        items: list[dict[str, Any]] = []
        for it in item_rows:
            mid = int(it["media_id"])
            mrow = media_by_id.get(mid)
            items.append(
                {
                    "position": int(it["position"]),
                    "media_id": mid,
                    "media_name": mrow["name"] if mrow else None,
                    "media_filename": mrow["filename"] if mrow else None,
                    "kind": mrow["kind"] if mrow else None,
                    "category": mrow["category"] if mrow else None,
                    "gap_sec": float(it["gap_sec"] if it["gap_sec"] is not None else 1.0),
                }
            )
        playlists.append(
            {
                "id": pl_id,
                "name": pl["name"],
                "description": pl["description"],
                "play_mode": pl["play_mode"] or "sequential",
                "play_count": int(pl["play_count"] or 1),
                "lead_in_media_id": lead_in_id,
                "lead_in_media_name": lead_in_row["name"] if lead_in_row else None,
                "lead_in_media_filename": lead_in_row["filename"] if lead_in_row else None,
                "lead_in_gap_sec": float(
                    pl["lead_in_gap_sec"] if pl["lead_in_gap_sec"] is not None else 2.0
                ),
                "rotation_index": int(pl["rotation_index"] or 0),
                "created_at": pl["created_at"],
                "items": items,
            }
        )

    def _target_meta(target_type: str | None, target_id: int | None) -> dict[str, Any]:
        if target_type in ("media", "toll") and target_id is not None:
            m = media_by_id.get(int(target_id))
            if m:
                return {"target_name": m["name"], "target_filename": m["filename"]}
        if target_type == "playlist" and target_id is not None:
            pname = playlist_by_id.get(int(target_id))
            if pname is not None:
                return {"target_name": pname}
        return {}

    settings: dict[str, Any] = dict(get_all_settings(conn))
    sf_id = str(settings.get("default_soundfont_id", "")).strip()
    if sf_id.isdigit():
        sf_row = media_by_id.get(int(sf_id))
        if sf_row:
            settings["default_soundfont_name"] = sf_row["name"]
            settings["default_soundfont_filename"] = sf_row["filename"]

    clock_row = conn.execute("SELECT * FROM clock_config WHERE id = 1").fetchone()
    clock_config: dict[str, Any] | None = None
    if clock_row:
        clock_config = dict(clock_row)
        clock_config["enabled"] = bool(clock_config["enabled"])
        clock_config["quarter_enabled"] = bool(clock_config["quarter_enabled"])
        clock_config["hourly_enabled"] = bool(clock_config["hourly_enabled"])
        for slot in ("q1", "q2", "q3", "q4", "strike"):
            slot_id = clock_config.get(f"{slot}_media_id")
            slot_row = media_by_id.get(int(slot_id)) if slot_id is not None else None
            clock_config[f"{slot}_media_name"] = slot_row["name"] if slot_row else None
            clock_config[f"{slot}_media_filename"] = slot_row["filename"] if slot_row else None

    profile_rows = conn.execute("SELECT * FROM liturgical_profiles ORDER BY id ASC").fetchall()
    liturgical_profiles: list[dict[str, Any]] = []
    for p in profile_rows:
        pd = dict(p)
        pd["is_silent"] = bool(pd["is_silent"])
        liturgical_profiles.append(pd)

    sched_rows = conn.execute("SELECT * FROM schedules ORDER BY time_hhmm ASC, id ASC").fetchall()
    schedules: list[dict[str, Any]] = []
    for s in sched_rows:
        sd = dict(s)
        sd["enabled"] = bool(sd["enabled"])
        sd.update(_target_meta(sd.get("target_type"), sd.get("target_id")))
        st_rows = conn.execute(
            """
            SELECT profile_slug, target_type, target_id, volume
            FROM schedule_season_targets
            WHERE schedule_id = ?
            ORDER BY id ASC
            """,
            (sd["id"],),
        ).fetchall()
        season_targets: list[dict[str, Any]] = []
        for st in st_rows:
            std = dict(st)
            std.update(_target_meta(std.get("target_type"), std.get("target_id")))
            season_targets.append(std)
        sd["season_targets"] = season_targets
        schedules.append(sd)

    ov_rows = conn.execute(
        "SELECT * FROM calendar_overrides ORDER BY date_mmdd_or_iso ASC, id ASC"
    ).fetchall()
    calendar_overrides: list[dict[str, Any]] = []
    for o in ov_rows:
        od = dict(o)
        od["is_annual"] = bool(od["is_annual"])
        od.update(_target_meta(od.get("target_type"), od.get("target_id")))
        calendar_overrides.append(od)

    mw_rows = conn.execute("SELECT * FROM mute_windows ORDER BY id ASC").fetchall()
    mute_windows: list[dict[str, Any]] = []
    for mw in mw_rows:
        mwd = dict(mw)
        mwd["enabled"] = bool(mwd["enabled"])
        mwd["is_recurring"] = bool(mwd["is_recurring"])
        mute_windows.append(mwd)

    qr_rows = conn.execute("SELECT * FROM quick_rings ORDER BY position ASC, id ASC").fetchall()
    quick_rings: list[dict[str, Any]] = []
    for qr in qr_rows:
        qrd = dict(qr)
        qrd.update(_target_meta(qrd.get("target_type"), qrd.get("target_id")))
        quick_rings.append(qrd)

    return {
        "format": "ecarillon-backup",
        "version": 1,
        "scope": scope,
        "exported_at": utc_now_iso(),
        "settings": settings,
        "clock_config": clock_config,
        "liturgical_profiles": liturgical_profiles,
        "playlists": playlists,
        "schedules": schedules,
        "calendar_overrides": calendar_overrides,
        "mute_windows": mute_windows,
        "quick_rings": quick_rings,
        "media_catalog": media_catalog,
    }


def _select_media_rows(
    conn: sqlite3.Connection,
    include_builtin: bool,
    include_soundfonts: bool,
    category: str | None = None,
) -> list[sqlite3.Row]:
    clauses: list[str] = []
    params: list[Any] = []
    if not include_builtin:
        clauses.append("is_builtin = 0")
    if not include_soundfonts:
        clauses.append("kind != 'soundfont'")
    if category is not None:
        clauses.append("category = ?")
        params.append(category)
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    return conn.execute(
        f"SELECT * FROM media_items {where_sql} ORDER BY category ASC, name ASC, id ASC",
        params,
    ).fetchall()


def _plan_archive_entries(
    rows: list[sqlite3.Row],
    config: Config,
) -> tuple[list[tuple[sqlite3.Row, Path, str]], list[dict[str, Any]], dict[int, str]]:
    used_lower: set[str] = set()
    planned: list[tuple[sqlite3.Row, Path, str]] = []
    missing_files: list[dict[str, Any]] = []
    archive_paths: dict[int, str] = {}

    for row in rows:
        src = _resolve_media_file(config, row)
        if not src.is_file():
            missing_files.append(
                {
                    "id": int(row["id"]),
                    "name": row["name"],
                    "filename": row["filename"],
                    "category": row["category"],
                }
            )
            continue

        cat_seg = _sanitize_segment(row["category"] or "Other", "Other")
        ext = Path(row["filename"]).suffix.lower()
        fallback_stem = _sanitize_segment(Path(row["filename"]).stem.replace("_", "-"), "track")
        base_stem = _sanitize_segment(row["name"] or "", fallback_stem)

        candidate = f"music/{cat_seg}/{base_stem}{ext}"
        counter = 2
        while candidate.lower() in used_lower:
            candidate = f"music/{cat_seg}/{base_stem} ({counter}){ext}"
            counter += 1
        used_lower.add(candidate.lower())

        planned.append((row, src, candidate))
        archive_paths[int(row["id"])] = candidate

    return planned, missing_files, archive_paths


def _compression_for_path(path: Path) -> tuple[int, dict[str, int]]:
    if path.suffix.lower() in STORED_EXTS:
        return zipfile.ZIP_STORED, {}
    return zipfile.ZIP_DEFLATED, {"compresslevel": 1}


def _write_music_zip(
    tmp_path: Path,
    planned: list[tuple[dict[str, Any], Path, str]],
    missing_files: list[dict[str, Any]],
    options: dict[str, Any],
) -> None:
    manifest = {
        "format": "ecarillon-music-backup",
        "version": 1,
        "exported_at": utc_now_iso(),
        "options": options,
        "item_count": len(planned),
        "items": [
            {
                "id": int(row["id"]),
                "name": row["name"],
                "filename": row["filename"],
                "kind": row["kind"],
                "category": row["category"],
                "duration_sec": float(row["duration_sec"] or 0.0),
                "is_builtin": bool(row["is_builtin"]),
                "archive_path": arc_path,
            }
            for row, _src, arc_path in planned
        ],
        "missing_files": missing_files,
    }
    readme = (
        "Steeple Bell (eCarillon) Music & Bell Library Backup\n"
        "===================================================\n\n"
        "Contents:\n"
        "- music/<Category>/<Title>.<ext>: Audio recordings, MIDI hymns, SoundFonts, and bells.\n"
        "- manifest.json: Full metadata catalog for every exported track.\n\n"
        "Re-importing into Steeple Bell:\n"
        "1. Unzip this archive.\n"
        "2. Open Library -> Upload Files or Folders in Steeple Bell.\n"
        '3. Keep "Use folder name as category when uploading folders" checked.\n'
        "4. Drag and drop the `music` folder (or any category subfolder) onto the uploader.\n"
    )
    with zipfile.ZipFile(tmp_path, mode="w", allowZip64=True) as zf:
        zf.writestr("manifest.json", json.dumps(manifest, indent=2, ensure_ascii=False), zipfile.ZIP_DEFLATED)
        zf.writestr("README.txt", readme, zipfile.ZIP_DEFLATED)
        for _row, src, arc_path in planned:
            method, kwargs = _compression_for_path(src)
            zf.write(src, arcname=arc_path, compress_type=method, **kwargs)


def _write_full_zip(
    tmp_path: Path,
    schedule_payload: dict[str, Any],
    planned: list[tuple[dict[str, Any], Path, str]],
) -> None:
    readme = (
        "Steeple Bell (eCarillon) Full Tower Backup\n"
        "==========================================\n\n"
        "Contents:\n"
        "- schedule-backup.json: Clock chimes, recurring & seasonal schedules, playlists,\n"
        "  liturgical profiles, calendar overrides, mute windows, quick rings, settings,\n"
        "  and media catalog entries (each linked via `archive_path`).\n"
        "- music/<Category>/<Title>.<ext>: All exported audio, MIDI, SoundFonts, and bells.\n\n"
        "Re-importing music:\n"
        "Unzip this archive, open Library -> Upload Files or Folders in Steeple Bell,\n"
        'keep "Use folder name as category when uploading folders" checked, and drop `music`.\n'
    )
    with zipfile.ZipFile(tmp_path, mode="w", allowZip64=True) as zf:
        zf.writestr(
            "schedule-backup.json",
            json.dumps(schedule_payload, indent=2, ensure_ascii=False),
            zipfile.ZIP_DEFLATED,
        )
        zf.writestr("README.txt", readme, zipfile.ZIP_DEFLATED)
        for _row, src, arc_path in planned:
            method, kwargs = _compression_for_path(src)
            zf.write(src, arcname=arc_path, compress_type=method, **kwargs)


@router.get("/summary")
def get_backup_summary(
    db: Database = Depends(get_db),
    config: Config = Depends(get_config),
) -> dict[str, Any]:
    with db.session() as conn:
        schedule_count = int(conn.execute("SELECT COUNT(*) FROM schedules").fetchone()[0])
        playlist_count = int(conn.execute("SELECT COUNT(*) FROM playlists").fetchone()[0])
        override_count = int(conn.execute("SELECT COUNT(*) FROM calendar_overrides").fetchone()[0])
        mute_window_count = int(conn.execute("SELECT COUNT(*) FROM mute_windows").fetchone()[0])
        quick_ring_count = int(conn.execute("SELECT COUNT(*) FROM quick_rings").fetchone()[0])
        media_rows = conn.execute(
            "SELECT id, filename, kind, is_builtin FROM media_items"
        ).fetchall()

    music_count = 0
    music_bytes = 0
    builtin_count = 0
    builtin_bytes = 0
    soundfont_count = 0
    soundfont_bytes = 0

    for row in media_rows:
        path = _resolve_media_file(config, row)
        size = path.stat().st_size if path.is_file() else 0
        if row["is_builtin"]:
            builtin_count += 1
            builtin_bytes += size
        elif row["kind"] == "soundfont":
            soundfont_count += 1
            soundfont_bytes += size
        else:
            music_count += 1
            music_bytes += size

    return {
        "schedule_count": schedule_count,
        "playlist_count": playlist_count,
        "override_count": override_count,
        "mute_window_count": mute_window_count,
        "quick_ring_count": quick_ring_count,
        "music_count": music_count,
        "music_bytes": music_bytes,
        "builtin_count": builtin_count,
        "builtin_bytes": builtin_bytes,
        "soundfont_count": soundfont_count,
        "soundfont_bytes": soundfont_bytes,
    }


@router.get("/schedule")
def download_schedule_backup(db: Database = Depends(get_db)) -> Response:
    with db.session() as conn:
        payload = build_schedule_backup_payload(conn, scope="schedule")
    content = json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")
    date_str = datetime.now().strftime("%Y-%m-%d")
    filename = f"steeple-bell-schedule-backup-{date_str}.json"
    return Response(
        content=content,
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/music")
async def download_music_backup(
    include_builtin: bool = True,
    include_soundfonts: bool = True,
    category: str | None = None,
    db: Database = Depends(get_db),
    config: Config = Depends(get_config),
) -> FileResponse:
    with db.session() as conn:
        rows = _select_media_rows(
            conn,
            include_builtin=include_builtin,
            include_soundfonts=include_soundfonts,
            category=category,
        )

    planned_rows, missing_files, _ = _plan_archive_entries(rows, config)
    planned_dicts = [(dict(row), src, arc) for row, src, arc in planned_rows]

    fd, tmp_name = tempfile.mkstemp(prefix="ecarillon-music-", suffix=".zip")
    os.close(fd)
    tmp_path = Path(tmp_name)

    options = {
        "include_builtin": include_builtin,
        "include_soundfonts": include_soundfonts,
        "category": category,
    }
    try:
        await asyncio.to_thread(_write_music_zip, tmp_path, planned_dicts, missing_files, options)
    except Exception:
        _unlink_quietly(tmp_path)
        raise

    date_str = datetime.now().strftime("%Y-%m-%d")
    if category:
        filename = f"steeple-bell-music-{_slugify_for_zip_name(category)}-{date_str}.zip"
    else:
        filename = f"steeple-bell-music-backup-{date_str}.zip"

    return FileResponse(
        tmp_path,
        media_type="application/zip",
        filename=filename,
        background=BackgroundTask(_unlink_quietly, tmp_path),
    )


@router.get("/full")
async def download_full_backup(
    include_builtin: bool = True,
    include_soundfonts: bool = True,
    db: Database = Depends(get_db),
    config: Config = Depends(get_config),
) -> FileResponse:
    with db.session() as conn:
        rows = _select_media_rows(
            conn,
            include_builtin=include_builtin,
            include_soundfonts=include_soundfonts,
            category=None,
        )
        planned_rows, _missing_files, archive_paths = _plan_archive_entries(rows, config)
        schedule_payload = build_schedule_backup_payload(
            conn,
            scope="full",
            archive_paths=archive_paths,
        )

    planned_dicts = [(dict(row), src, arc) for row, src, arc in planned_rows]
    fd, tmp_name = tempfile.mkstemp(prefix="ecarillon-full-", suffix=".zip")
    os.close(fd)
    tmp_path = Path(tmp_name)

    try:
        await asyncio.to_thread(_write_full_zip, tmp_path, schedule_payload, planned_dicts)
    except Exception:
        _unlink_quietly(tmp_path)
        raise

    date_str = datetime.now().strftime("%Y-%m-%d")
    filename = f"steeple-bell-full-backup-{date_str}.zip"
    return FileResponse(
        tmp_path,
        media_type="application/zip",
        filename=filename,
        background=BackgroundTask(_unlink_quietly, tmp_path),
    )
