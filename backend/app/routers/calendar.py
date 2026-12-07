from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from ..auth import get_db, require_user
from ..db import Database, get_all_settings, utc_now_iso
from ..models import CalendarOverrideIn, LiturgicalProfileIn, MuteWindowIn
from ..scheduler.liturgical import TRADITIONS, liturgical_season, season_color, upcoming_feasts

router = APIRouter(prefix="/api/calendar", tags=["calendar"], dependencies=[Depends(require_user)])


@router.get("/liturgical/{year}")
def get_liturgical_year(
    year: int,
    tradition: str | None = None,
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    if year < 1900 or year > 2200:
        raise HTTPException(status_code=400, detail="Year out of supported range")
    with db.session() as conn:
        active_trad = tradition or get_all_settings(conn).get("liturgical_tradition", "episcopal")
    if active_trad not in TRADITIONS:
        active_trad = "episcopal"
    today_season = liturgical_season(date.today(), tradition=active_trad)
    return {
        "year": year,
        "tradition": active_trad,
        "traditions": [{"slug": k, **v} for k, v in TRADITIONS.items()],
        "today_season": today_season,
        "today_color": season_color(today_season),
        "feasts": upcoming_feasts(year, tradition=active_trad),
    }


@router.get("/profiles")
def list_profiles(db: Database = Depends(get_db)) -> list[dict[str, Any]]:
    with db.session() as conn:
        rows = conn.execute("SELECT * FROM liturgical_profiles ORDER BY id ASC").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["is_silent"] = bool(d["is_silent"])
        out.append(d)
    return out


@router.post("/profiles")
def create_profile(body: LiturgicalProfileIn, db: Database = Depends(get_db)) -> dict[str, Any]:
    with db.session() as conn:
        try:
            cur = conn.execute(
                """
                INSERT INTO liturgical_profiles (slug, name, description, is_silent, default_volume)
                VALUES (?, ?, ?, ?, ?)
                """,
                (body.slug, body.name, body.description, int(body.is_silent), body.default_volume),
            )
        except Exception as exc:
            raise HTTPException(status_code=409, detail="Profile slug already exists") from exc
        row = conn.execute("SELECT * FROM liturgical_profiles WHERE id = ?", (cur.lastrowid,)).fetchone()
    d = dict(row)
    d["is_silent"] = bool(d["is_silent"])
    return d


@router.put("/profiles/{profile_id}")
def update_profile(profile_id: int, body: LiturgicalProfileIn, db: Database = Depends(get_db)) -> dict[str, Any]:
    with db.session() as conn:
        cur = conn.execute(
            """
            UPDATE liturgical_profiles
            SET slug = ?, name = ?, description = ?, is_silent = ?, default_volume = ?
            WHERE id = ?
            """,
            (body.slug, body.name, body.description, int(body.is_silent), body.default_volume, profile_id),
        )
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Profile not found")
        row = conn.execute("SELECT * FROM liturgical_profiles WHERE id = ?", (profile_id,)).fetchone()
    d = dict(row)
    d["is_silent"] = bool(d["is_silent"])
    return d


@router.delete("/profiles/{profile_id}")
def delete_profile(profile_id: int, db: Database = Depends(get_db)) -> dict[str, bool]:
    with db.session() as conn:
        cur = conn.execute("DELETE FROM liturgical_profiles WHERE id = ?", (profile_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Profile not found")
    return {"ok": True}


@router.get("/overrides")
def list_overrides(db: Database = Depends(get_db)) -> list[dict[str, Any]]:
    with db.session() as conn:
        rows = conn.execute("SELECT * FROM calendar_overrides ORDER BY date_mmdd_or_iso ASC, id ASC").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["is_annual"] = bool(d["is_annual"])
        out.append(d)
    return out


@router.post("/overrides")
def create_override(body: CalendarOverrideIn, db: Database = Depends(get_db)) -> dict[str, Any]:
    with db.session() as conn:
        cur = conn.execute(
            """
            INSERT INTO calendar_overrides (name, date_mmdd_or_iso, is_annual, override_type, profile_slug, time_hhmm, target_type, target_id, volume, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                body.name,
                body.date_mmdd_or_iso,
                int(body.is_annual),
                body.override_type,
                body.profile_slug,
                body.time_hhmm,
                body.target_type,
                body.target_id,
                body.volume,
                utc_now_iso(),
            ),
        )
        row = conn.execute("SELECT * FROM calendar_overrides WHERE id = ?", (cur.lastrowid,)).fetchone()
    d = dict(row)
    d["is_annual"] = bool(d["is_annual"])
    return d


@router.delete("/overrides/{override_id}")
def delete_override(override_id: int, db: Database = Depends(get_db)) -> dict[str, bool]:
    with db.session() as conn:
        cur = conn.execute("DELETE FROM calendar_overrides WHERE id = ?", (override_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Override not found")
    return {"ok": True}


@router.get("/mutes")
def list_mutes(db: Database = Depends(get_db)) -> list[dict[str, Any]]:
    with db.session() as conn:
        rows = conn.execute("SELECT * FROM mute_windows ORDER BY id DESC").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["enabled"] = bool(d["enabled"])
        d["is_recurring"] = bool(d["is_recurring"])
        out.append(d)
    return out


@router.post("/mutes")
def create_mute(body: MuteWindowIn, db: Database = Depends(get_db)) -> dict[str, Any]:
    with db.session() as conn:
        cur = conn.execute(
            """
            INSERT INTO mute_windows (name, enabled, is_recurring, days_of_week, start_time, end_time, start_datetime, end_datetime, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                body.name,
                int(body.enabled),
                int(body.is_recurring),
                body.days_of_week,
                body.start_time,
                body.end_time,
                body.start_datetime,
                body.end_datetime,
                utc_now_iso(),
            ),
        )
        row = conn.execute("SELECT * FROM mute_windows WHERE id = ?", (cur.lastrowid,)).fetchone()
    d = dict(row)
    d["enabled"] = bool(d["enabled"])
    d["is_recurring"] = bool(d["is_recurring"])
    return d


@router.put("/mutes/{mute_id}")
def update_mute(mute_id: int, body: MuteWindowIn, db: Database = Depends(get_db)) -> dict[str, Any]:
    with db.session() as conn:
        cur = conn.execute(
            """
            UPDATE mute_windows
            SET name = ?, enabled = ?, is_recurring = ?, days_of_week = ?, start_time = ?, end_time = ?, start_datetime = ?, end_datetime = ?
            WHERE id = ?
            """,
            (
                body.name,
                int(body.enabled),
                int(body.is_recurring),
                body.days_of_week,
                body.start_time,
                body.end_time,
                body.start_datetime,
                body.end_datetime,
                mute_id,
            ),
        )
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Mute window not found")
        row = conn.execute("SELECT * FROM mute_windows WHERE id = ?", (mute_id,)).fetchone()
    d = dict(row)
    d["enabled"] = bool(d["enabled"])
    d["is_recurring"] = bool(d["is_recurring"])
    return d


@router.delete("/mutes/{mute_id}")
def delete_mute(mute_id: int, db: Database = Depends(get_db)) -> dict[str, bool]:
    with db.session() as conn:
        cur = conn.execute("DELETE FROM mute_windows WHERE id = ?", (mute_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Mute window not found")
    return {"ok": True}
