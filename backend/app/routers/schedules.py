from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from ..auth import get_db, require_user
from ..db import Database, utc_now_iso
from ..models import ClockConfigUpdate, QuickRingIn, ScheduleIn

router = APIRouter(prefix="/api", tags=["schedules"], dependencies=[Depends(require_user)])


@router.get("/clock")
def get_clock_config(db: Database = Depends(get_db)) -> dict[str, Any]:
    with db.session() as conn:
        row = conn.execute("SELECT * FROM clock_config WHERE id = 1").fetchone()
    d = dict(row)
    d["enabled"] = bool(d["enabled"])
    d["quarter_enabled"] = bool(d["quarter_enabled"])
    d["hourly_enabled"] = bool(d["hourly_enabled"])
    return d


@router.put("/clock")
def update_clock_config(body: ClockConfigUpdate, db: Database = Depends(get_db)) -> dict[str, Any]:
    with db.session() as conn:
        conn.execute(
            """
            UPDATE clock_config
            SET enabled = ?, active_start = ?, active_end = ?, quarter_enabled = ?,
                q1_media_id = ?, q2_media_id = ?, q3_media_id = ?, q4_media_id = ?,
                hourly_enabled = ?, strike_media_id = ?, strike_interval_sec = ?, clock_volume = ?
            WHERE id = 1
            """,
            (
                int(body.enabled),
                body.active_start,
                body.active_end,
                int(body.quarter_enabled),
                body.q1_media_id,
                body.q2_media_id,
                body.q3_media_id,
                body.q4_media_id,
                int(body.hourly_enabled),
                body.strike_media_id,
                body.strike_interval_sec,
                body.clock_volume,
            ),
        )
    return get_clock_config(db)


def _serialize_schedule(conn: Any, row: Any) -> dict[str, Any]:
    d = dict(row)
    d["enabled"] = bool(d["enabled"])
    targets = conn.execute(
        """
        SELECT profile_slug, target_type, target_id, volume
        FROM schedule_season_targets
        WHERE schedule_id = ?
        ORDER BY id ASC
        """,
        (d["id"],),
    ).fetchall()
    d["season_targets"] = [dict(t) for t in targets]
    return d


def _replace_season_targets(conn: Any, schedule_id: int, targets: list[Any]) -> None:
    conn.execute("DELETE FROM schedule_season_targets WHERE schedule_id = ?", (schedule_id,))
    seen: set[str] = set()
    for t in targets:
        if t.profile_slug in seen:
            continue
        seen.add(t.profile_slug)
        conn.execute(
            """
            INSERT INTO schedule_season_targets (schedule_id, profile_slug, target_type, target_id, volume)
            VALUES (?, ?, ?, ?, ?)
            """,
            (schedule_id, t.profile_slug, t.target_type, t.target_id, t.volume),
        )


@router.get("/schedules")
def list_schedules(db: Database = Depends(get_db)) -> list[dict[str, Any]]:
    with db.session() as conn:
        rows = conn.execute("SELECT * FROM schedules ORDER BY time_hhmm ASC, id ASC").fetchall()
        return [_serialize_schedule(conn, r) for r in rows]


@router.post("/schedules")
def create_schedule(body: ScheduleIn, db: Database = Depends(get_db)) -> dict[str, Any]:
    with db.session() as conn:
        cur = conn.execute(
            """
            INSERT INTO schedules (name, enabled, days_of_week, time_hhmm, target_type, target_id, profile_slug, volume, priority, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                body.name,
                int(body.enabled),
                body.days_of_week,
                body.time_hhmm,
                body.target_type,
                body.target_id,
                body.profile_slug,
                body.volume,
                body.priority,
                utc_now_iso(),
            ),
        )
        sched_id = cur.lastrowid
        assert sched_id is not None
        _replace_season_targets(conn, sched_id, body.season_targets)
        row = conn.execute("SELECT * FROM schedules WHERE id = ?", (sched_id,)).fetchone()
        return _serialize_schedule(conn, row)


@router.put("/schedules/{schedule_id}")
def update_schedule(schedule_id: int, body: ScheduleIn, db: Database = Depends(get_db)) -> dict[str, Any]:
    with db.session() as conn:
        cur = conn.execute(
            """
            UPDATE schedules
            SET name = ?, enabled = ?, days_of_week = ?, time_hhmm = ?, target_type = ?,
                target_id = ?, profile_slug = ?, volume = ?, priority = ?
            WHERE id = ?
            """,
            (
                body.name,
                int(body.enabled),
                body.days_of_week,
                body.time_hhmm,
                body.target_type,
                body.target_id,
                body.profile_slug,
                body.volume,
                body.priority,
                schedule_id,
            ),
        )
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Schedule not found")
        _replace_season_targets(conn, schedule_id, body.season_targets)
        row = conn.execute("SELECT * FROM schedules WHERE id = ?", (schedule_id,)).fetchone()
        return _serialize_schedule(conn, row)


@router.delete("/schedules/{schedule_id}")
def delete_schedule(schedule_id: int, db: Database = Depends(get_db)) -> dict[str, bool]:
    with db.session() as conn:
        cur = conn.execute("DELETE FROM schedules WHERE id = ?", (schedule_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Schedule not found")
    return {"ok": True}


@router.get("/quick-rings")
def list_quick_rings(db: Database = Depends(get_db)) -> list[dict[str, Any]]:
    with db.session() as conn:
        rows = conn.execute("SELECT * FROM quick_rings ORDER BY position ASC, id ASC").fetchall()
    return [dict(r) for r in rows]


@router.post("/quick-rings")
def create_quick_ring(body: QuickRingIn, db: Database = Depends(get_db)) -> dict[str, Any]:
    with db.session() as conn:
        cur = conn.execute(
            """
            INSERT INTO quick_rings (name, icon, target_type, target_id, toll_count, toll_interval_sec, volume, position)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                body.name,
                body.icon,
                body.target_type,
                body.target_id,
                body.toll_count,
                body.toll_interval_sec,
                body.volume,
                body.position,
            ),
        )
        row = conn.execute("SELECT * FROM quick_rings WHERE id = ?", (cur.lastrowid,)).fetchone()
    return dict(row)


@router.put("/quick-rings/{quick_id}")
def update_quick_ring(quick_id: int, body: QuickRingIn, db: Database = Depends(get_db)) -> dict[str, Any]:
    with db.session() as conn:
        cur = conn.execute(
            """
            UPDATE quick_rings
            SET name = ?, icon = ?, target_type = ?, target_id = ?, toll_count = ?, toll_interval_sec = ?, volume = ?, position = ?
            WHERE id = ?
            """,
            (
                body.name,
                body.icon,
                body.target_type,
                body.target_id,
                body.toll_count,
                body.toll_interval_sec,
                body.volume,
                body.position,
                quick_id,
            ),
        )
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Quick ring not found")
        row = conn.execute("SELECT * FROM quick_rings WHERE id = ?", (quick_id,)).fetchone()
    return dict(row)


@router.delete("/quick-rings/{quick_id}")
def delete_quick_ring(quick_id: int, db: Database = Depends(get_db)) -> dict[str, bool]:
    with db.session() as conn:
        cur = conn.execute("DELETE FROM quick_rings WHERE id = ?", (quick_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Quick ring not found")
    return {"ok": True}
