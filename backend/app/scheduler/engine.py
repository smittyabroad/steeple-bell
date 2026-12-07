from __future__ import annotations

import asyncio
import contextlib
from datetime import date, datetime, timedelta
from typing import Any

from ..audio.base import PlaybackManager, Priority
from ..db import Database, get_all_settings, set_setting
from .liturgical import TRADITIONS, liturgical_season, season_color


def _weekday_csv_matches(days_csv: str, py_weekday: int) -> bool:
    """Check if Python weekday (0=Mon..6=Sun) is in comma-separated list."""
    allowed = {p.strip() for p in days_csv.split(",") if p.strip()}
    return str(py_weekday) in allowed


def _hhmm_in_range(cur: str, start: str, end: str) -> bool:
    if start <= end:
        return start <= cur <= end
    return cur >= start or cur <= end


class SchedulerEngine:
    def __init__(self, db: Database, playback: PlaybackManager) -> None:
        self.db = db
        self.playback = playback
        self._task: asyncio.Task[None] | None = None
        self._running = False
        self._last_minute_key: str | None = None

    def get_active_profile(self, dt: datetime) -> dict[str, Any]:
        d = dt.date()
        iso_date = d.isoformat()
        mmdd = d.strftime("%m-%d")

        with self.db.session() as conn:
            settings = get_all_settings(conn)
            tradition = settings.get("liturgical_tradition", "episcopal")
            if tradition not in TRADITIONS:
                tradition = "episcopal"
            default_slug = liturgical_season(d, tradition=tradition)

            override = conn.execute(
                """
                SELECT profile_slug, name FROM calendar_overrides
                WHERE override_type = 'profile'
                  AND ((is_annual = 0 AND date_mmdd_or_iso = ?) OR (is_annual = 1 AND date_mmdd_or_iso = ?))
                ORDER BY is_annual ASC, id DESC
                LIMIT 1
                """,
                (iso_date, mmdd),
            ).fetchone()
            slug = override["profile_slug"] if override and override["profile_slug"] else default_slug
            prof = conn.execute(
                "SELECT * FROM liturgical_profiles WHERE slug = ?",
                (slug,),
            ).fetchone()
            if not prof:
                prof = conn.execute("SELECT * FROM liturgical_profiles WHERE slug = 'ordinary'").fetchone()

        resolved_slug = prof["slug"] if prof else default_slug
        return {
            "slug": resolved_slug,
            "name": prof["name"] if prof else default_slug.title(),
            "is_silent": bool(prof["is_silent"]) if prof else False,
            "default_volume": prof["default_volume"] if prof else 80,
            "override_name": override["name"] if override else None,
            "computed_season": default_slug,
            "tradition": tradition,
            "tradition_name": TRADITIONS[tradition]["name"],
            "color": season_color(resolved_slug),
        }

    def is_muted_at(self, dt: datetime) -> tuple[bool, str | None]:
        d = dt.date()
        iso_date = d.isoformat()
        mmdd = d.strftime("%m-%d")
        hhmm = dt.strftime("%H:%M")

        with self.db.session() as conn:
            settings = get_all_settings(conn)
            if settings.get("master_mute", "false") == "true":
                mute_until = settings.get("mute_until", "")
                if mute_until:
                    try:
                        until_dt = datetime.fromisoformat(mute_until)
                        if dt >= until_dt:
                            set_setting(conn, "master_mute", "false")
                            set_setting(conn, "mute_until", "")
                        else:
                            return True, f"Master mute until {until_dt.strftime('%H:%M')}"
                    except ValueError:
                        return True, "Master mute active"
                else:
                    return True, "Master mute active"

            date_mute = conn.execute(
                """
                SELECT name FROM calendar_overrides
                WHERE override_type = 'mute'
                  AND ((is_annual = 0 AND date_mmdd_or_iso = ?) OR (is_annual = 1 AND date_mmdd_or_iso = ?))
                LIMIT 1
                """,
                (iso_date, mmdd),
            ).fetchone()
            if date_mute:
                return True, f"Calendar mute: {date_mute['name']}"

            windows = conn.execute("SELECT * FROM mute_windows WHERE enabled = 1").fetchall()
            for w in windows:
                if w["is_recurring"]:
                    st = w["start_time"] or ""
                    et = w["end_time"] or ""
                    if not st or not et:
                        continue
                    if st <= et:
                        if _weekday_csv_matches(w["days_of_week"], d.weekday()) and st <= hhmm < et:
                            return True, f"Mute window: {w['name']}"
                    else:
                        # Overnight recurring window
                        prev_day = (d.weekday() - 1) % 7
                        if (hhmm >= st and _weekday_csv_matches(w["days_of_week"], d.weekday())) or (
                            hhmm < et and _weekday_csv_matches(w["days_of_week"], prev_day)
                        ):
                            return True, f"Mute window: {w['name']}"
                else:
                    sdt_str = w["start_datetime"] or ""
                    edt_str = w["end_datetime"] or ""
                    if sdt_str and edt_str:
                        try:
                            sdt = datetime.fromisoformat(sdt_str)
                            edt = datetime.fromisoformat(edt_str)
                            if sdt <= dt.replace(tzinfo=None) < edt:
                                return True, f"Mute window: {w['name']}"
                        except ValueError:
                            continue
        return False, None

    def _collect_due_events(self, dt: datetime) -> list[dict[str, Any]]:
        d = dt.date()
        iso_date = d.isoformat()
        mmdd = d.strftime("%m-%d")
        hhmm = dt.strftime("%H:%M")
        profile = self.get_active_profile(dt)

        events: list[dict[str, Any]] = []
        with self.db.session() as conn:
            # 1. Special calendar events
            cal_events = conn.execute(
                """
                SELECT * FROM calendar_overrides
                WHERE override_type = 'event' AND time_hhmm = ?
                  AND ((is_annual = 0 AND date_mmdd_or_iso = ?) OR (is_annual = 1 AND date_mmdd_or_iso = ?))
                ORDER BY id ASC
                """,
                (hhmm, iso_date, mmdd),
            ).fetchall()
            for ev in cal_events:
                if ev["target_type"] and ev["target_id"]:
                    events.append(
                        {
                            "kind": "target",
                            "title": ev["name"],
                            "source": "calendar",
                            "priority": Priority.SPECIAL,
                            "target_type": ev["target_type"],
                            "target_id": ev["target_id"],
                            "volume": ev["volume"],
                        }
                    )

            # 2. Recurring schedules
            scheds = conn.execute(
                "SELECT * FROM schedules WHERE enabled = 1 AND time_hhmm = ? ORDER BY priority DESC, id ASC",
                (hhmm,),
            ).fetchall()
            for sc in scheds:
                if not _weekday_csv_matches(sc["days_of_week"], d.weekday()):
                    continue
                season_row = conn.execute(
                    """
                    SELECT target_type, target_id, volume
                    FROM schedule_season_targets
                    WHERE schedule_id = ? AND profile_slug = ?
                    """,
                    (sc["id"], profile["slug"]),
                ).fetchone()
                if season_row:
                    t_type = season_row["target_type"]
                    t_id = season_row["target_id"]
                    t_vol = season_row["volume"] if season_row["volume"] is not None else sc["volume"]
                else:
                    if sc["profile_slug"] not in ("all", profile["slug"]):
                        continue
                    t_type = sc["target_type"]
                    t_id = sc["target_id"]
                    t_vol = sc["volume"]
                events.append(
                    {
                        "kind": "target",
                        "title": sc["name"],
                        "source": "schedule",
                        "priority": int(sc["priority"]),
                        "target_type": t_type,
                        "target_id": t_id,
                        "volume": t_vol,
                    }
                )

            # 3. Clock chimes (quarter-hour and hourly)
            clock = conn.execute("SELECT * FROM clock_config WHERE id = 1").fetchone()
            if clock and clock["enabled"] and _hhmm_in_range(hhmm, clock["active_start"], clock["active_end"]):
                minute = dt.minute
                if minute == 0 and (clock["quarter_enabled"] or clock["hourly_enabled"]):
                    hour_12 = dt.hour % 12 or 12
                    events.append(
                        {
                            "kind": "hour",
                            "title": f"{hour_12} o'clock Chime",
                            "source": "clock",
                            "priority": Priority.HOURLY if clock["hourly_enabled"] else Priority.QUARTER,
                            "quarter_media_id": clock["q4_media_id"] if clock["quarter_enabled"] else None,
                            "strike_media_id": clock["strike_media_id"] if clock["hourly_enabled"] else None,
                            "hour_12": hour_12,
                            "strike_interval_sec": float(clock["strike_interval_sec"]),
                            "volume": int(clock["clock_volume"]),
                        }
                    )
                elif minute in (15, 30, 45) and clock["quarter_enabled"]:
                    col = {15: "q1_media_id", 30: "q2_media_id", 45: "q3_media_id"}[minute]
                    q_id = clock[col]
                    if q_id:
                        events.append(
                            {
                                "kind": "target",
                                "title": f":{minute:02d} Quarter Chime",
                                "source": "clock",
                                "priority": Priority.QUARTER,
                                "target_type": "media",
                                "target_id": q_id,
                                "volume": int(clock["clock_volume"]),
                            }
                        )

        events.sort(key=lambda e: e["priority"], reverse=True)
        return events

    async def evaluate_minute(self, dt: datetime) -> bool:
        """Evaluate and trigger highest-priority scheduled event for `dt`'s minute."""
        events = self._collect_due_events(dt)
        if not events:
            return False

        profile = self.get_active_profile(dt)
        if profile["is_silent"]:
            self.playback.log_activity(
                "schedule",
                events[0]["title"],
                events[0]["source"],
                "skipped",
                f"Silent profile active ({profile['name']})",
            )
            return False

        muted, reason = self.is_muted_at(dt)
        if muted:
            self.playback.log_activity(
                "schedule",
                events[0]["title"],
                events[0]["source"],
                "skipped",
                reason or "Muted",
            )
            return False

        chosen = events[0]
        if chosen["kind"] == "hour":
            return await self.playback.play_hour_sequence(
                quarter_media_id=chosen["quarter_media_id"],
                strike_media_id=chosen["strike_media_id"],
                hour_12=chosen["hour_12"],
                strike_interval_sec=chosen["strike_interval_sec"],
                volume=chosen["volume"],
                source="clock",
            )

        if chosen["target_type"] == "playlist":
            return await self.playback.play_playlist(
                playlist_id=chosen["target_id"],
                source=chosen["source"],
                priority=chosen["priority"],
                event_type="schedule",
                volume=chosen["volume"],
            )

        return await self.playback.play_media(
            media_id=chosen["target_id"],
            source=chosen["source"],
            priority=chosen["priority"],
            event_type="schedule" if chosen["source"] != "clock" else "clock",
            volume=chosen["volume"],
        )

    def get_next_event(self, now: datetime | None = None) -> dict[str, Any] | None:
        ref_now = now or datetime.now()
        base = ref_now.replace(second=0, microsecond=0) + timedelta(minutes=1)

        with self.db.session() as conn:
            settings = get_all_settings(conn)
            profiles = {
                r["slug"]: dict(r)
                for r in conn.execute("SELECT * FROM liturgical_profiles").fetchall()
            }
            cal_overrides = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM calendar_overrides ORDER BY is_annual ASC, id ASC"
                ).fetchall()
            ]
            scheds = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM schedules WHERE enabled = 1 ORDER BY priority DESC, id ASC"
                ).fetchall()
            ]
            season_targets = {
                (r["schedule_id"], r["profile_slug"]): dict(r)
                for r in conn.execute(
                    "SELECT schedule_id, profile_slug, target_type, target_id, volume FROM schedule_season_targets"
                ).fetchall()
            }
            clock_row = conn.execute("SELECT * FROM clock_config WHERE id = 1").fetchone()
            clock = dict(clock_row) if clock_row else None
            mute_windows = [
                dict(r)
                for r in conn.execute("SELECT * FROM mute_windows WHERE enabled = 1").fetchall()
            ]

        master_mute = settings.get("master_mute", "false") == "true"
        mute_until_dt: datetime | None = None
        if master_mute:
            mute_until = settings.get("mute_until", "")
            if not mute_until:
                return None
            try:
                mute_until_dt = datetime.fromisoformat(mute_until)
            except ValueError:
                return None

        candidate_hhmms: set[str] = set()
        for ev in cal_overrides:
            if ev["override_type"] == "event" and ev["time_hhmm"] and ev["target_type"] and ev["target_id"]:
                candidate_hhmms.add(ev["time_hhmm"])
        for sc in scheds:
            if sc["time_hhmm"]:
                candidate_hhmms.add(sc["time_hhmm"])
        if clock and clock["enabled"]:
            if clock["quarter_enabled"] or clock["hourly_enabled"]:
                for h in range(24):
                    candidate_hhmms.add(f"{h:02d}:00")
            if clock["quarter_enabled"]:
                for h in range(24):
                    for m in (15, 30, 45):
                        candidate_hhmms.add(f"{h:02d}:{m:02d}")
        if not candidate_hhmms:
            return None

        tradition = settings.get("liturgical_tradition", "episcopal")
        if tradition not in TRADITIONS:
            tradition = "episcopal"

        day_cache: dict[date, tuple[str, bool, bool]] = {}

        def _day_info(d: date) -> tuple[str, bool, bool]:
            cached = day_cache.get(d)
            if cached is not None:
                return cached
            iso_date = d.isoformat()
            mmdd = d.strftime("%m-%d")
            default_slug = liturgical_season(d, tradition=tradition)

            best_override: dict[str, Any] | None = None
            date_muted = False
            for ov in cal_overrides:
                matches = (ov["is_annual"] == 0 and ov["date_mmdd_or_iso"] == iso_date) or (
                    ov["is_annual"] == 1 and ov["date_mmdd_or_iso"] == mmdd
                )
                if not matches:
                    continue
                if ov["override_type"] == "profile":
                    # cal_overrides is ordered by is_annual ASC, id ASC;
                    # lowest is_annual then highest id matches ORDER BY is_annual ASC, id DESC LIMIT 1
                    if best_override is None or ov["is_annual"] < best_override["is_annual"] or (
                        ov["is_annual"] == best_override["is_annual"] and ov["id"] > best_override["id"]
                    ):
                        best_override = ov
                elif ov["override_type"] == "mute":
                    date_muted = True

            slug = (
                best_override["profile_slug"]
                if best_override and best_override["profile_slug"]
                else default_slug
            )
            prof = profiles.get(slug) or profiles.get("ordinary")
            resolved_slug = prof["slug"] if prof else default_slug
            is_silent = bool(prof["is_silent"]) if prof else False
            info = (resolved_slug, is_silent, date_muted)
            day_cache[d] = info
            return info

        def _is_window_muted(dt: datetime, d: date, hhmm: str) -> bool:
            for w in mute_windows:
                if w["is_recurring"]:
                    st = w["start_time"] or ""
                    et = w["end_time"] or ""
                    if not st or not et:
                        continue
                    if st <= et:
                        if _weekday_csv_matches(w["days_of_week"], d.weekday()) and st <= hhmm < et:
                            return True
                    else:
                        prev_day = (d.weekday() - 1) % 7
                        if (hhmm >= st and _weekday_csv_matches(w["days_of_week"], d.weekday())) or (
                            hhmm < et and _weekday_csv_matches(w["days_of_week"], prev_day)
                        ):
                            return True
                else:
                    sdt_str = w["start_datetime"] or ""
                    edt_str = w["end_datetime"] or ""
                    if sdt_str and edt_str:
                        try:
                            sdt = datetime.fromisoformat(sdt_str)
                            edt = datetime.fromisoformat(edt_str)
                            if sdt <= dt.replace(tzinfo=None) < edt:
                                return True
                        except ValueError:
                            continue
            return False

        for offset in range(48 * 60):
            cand = base + timedelta(minutes=offset)
            hhmm = cand.strftime("%H:%M")
            if hhmm not in candidate_hhmms:
                continue
            if master_mute and mute_until_dt is not None and cand < mute_until_dt:
                continue

            d = cand.date()
            resolved_slug, is_silent, date_muted = _day_info(d)
            if is_silent or date_muted:
                continue
            if _is_window_muted(cand, d, hhmm):
                continue

            iso_date = d.isoformat()
            mmdd = d.strftime("%m-%d")
            events: list[dict[str, Any]] = []

            for ev in cal_overrides:
                if (
                    ev["override_type"] == "event"
                    and ev["time_hhmm"] == hhmm
                    and ev["target_type"]
                    and ev["target_id"]
                    and (
                        (ev["is_annual"] == 0 and ev["date_mmdd_or_iso"] == iso_date)
                        or (ev["is_annual"] == 1 and ev["date_mmdd_or_iso"] == mmdd)
                    )
                ):
                    events.append(
                        {
                            "title": ev["name"],
                            "source": "calendar",
                            "priority": Priority.SPECIAL,
                        }
                    )

            for sc in scheds:
                if sc["time_hhmm"] != hhmm or not _weekday_csv_matches(sc["days_of_week"], d.weekday()):
                    continue
                if (sc["id"], resolved_slug) not in season_targets and sc["profile_slug"] not in ("all", resolved_slug):
                    continue
                events.append(
                    {
                        "title": sc["name"],
                        "source": "schedule",
                        "priority": int(sc["priority"]),
                    }
                )

            if clock and clock["enabled"] and _hhmm_in_range(hhmm, clock["active_start"], clock["active_end"]):
                minute = cand.minute
                if minute == 0 and (clock["quarter_enabled"] or clock["hourly_enabled"]):
                    hour_12 = cand.hour % 12 or 12
                    events.append(
                        {
                            "title": f"{hour_12} o'clock Chime",
                            "source": "clock",
                            "priority": Priority.HOURLY if clock["hourly_enabled"] else Priority.QUARTER,
                        }
                    )
                elif minute in (15, 30, 45) and clock["quarter_enabled"]:
                    col = {15: "q1_media_id", 30: "q2_media_id", 45: "q3_media_id"}[minute]
                    if clock[col]:
                        events.append(
                            {
                                "title": f":{minute:02d} Quarter Chime",
                                "source": "clock",
                                "priority": Priority.QUARTER,
                            }
                        )

            if events:
                events.sort(key=lambda e: e["priority"], reverse=True)
                top = events[0]
                return {
                    "title": top["title"],
                    "source": top["source"],
                    "scheduled_at": cand.isoformat(),
                    "seconds_until": int((cand - ref_now).total_seconds()),
                }

        return None

    async def start(self) -> None:
        self._running = True
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        self._running = False
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _loop(self) -> None:
        while self._running:
            now = datetime.now()
            minute_key = now.strftime("%Y-%m-%d %H:%M")
            if minute_key != self._last_minute_key:
                self._last_minute_key = minute_key
                try:
                    await self.evaluate_minute(now)
                except Exception as exc:
                    self.playback.log_activity("schedule", "Scheduler Error", "system", "error", str(exc))
            # Sleep until 0.1s past the next minute boundary (or max 1s ticks for responsive mute/time changes)
            await asyncio.sleep(1.0)
