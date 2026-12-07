from __future__ import annotations

import asyncio
from datetime import datetime
from pathlib import Path

from app.audio.base import AudioBackend, AudioDevice, PlaybackManager, Priority
from app.audio.synth import seed_builtin_assets
from app.config import Config
from app.db import init_db, set_setting, utc_now_iso
from app.scheduler.engine import SchedulerEngine


class FakeAudioBackend(AudioBackend):
    def __init__(self, hold_sec: float = 0.0) -> None:
        self.calls: list[tuple[str, str, int]] = []
        self.hold_sec = hold_sec
        self.stopped = 0

    async def list_devices(self, fiio_vid: str = "2972") -> list[AudioDevice]:
        return []

    async def detect_fiio(self, fiio_vid: str = "2972") -> AudioDevice | None:
        return None

    async def play_audio(
        self, path: Path, volume: int, preroll_ms: int, tail_ms: int, device_id: str = "auto", fiio_vid: str = "2972"
    ) -> None:
        self.calls.append(("audio", path.name, volume))
        if self.hold_sec > 0:
            await asyncio.sleep(self.hold_sec)

    async def play_midi(
        self,
        midi_path: Path,
        soundfont_path: Path | None,
        volume: int,
        preroll_ms: int,
        tail_ms: int,
        device_id: str = "auto",
        fiio_vid: str = "2972",
    ) -> None:
        self.calls.append(("midi", midi_path.name, volume))
        if self.hold_sec > 0:
            await asyncio.sleep(self.hold_sec)

    async def stop(self) -> None:
        self.stopped += 1

    async def probe_duration(self, path: Path, kind: str) -> float:
        return 1.0


def _setup_engine(tmp_path: Path, hold_sec: float = 0.0) -> tuple[Config, object, FakeAudioBackend, PlaybackManager, SchedulerEngine]:
    cfg = Config(host="127.0.0.1", port=8080, data_dir=tmp_path, rp_id=None, origin=None, fiio_vid="2972")
    db = init_db(cfg)
    seed_builtin_assets(db, cfg)
    backend = FakeAudioBackend(hold_sec=hold_sec)
    playback = PlaybackManager(db, cfg, backend)
    scheduler = SchedulerEngine(db, playback)
    return cfg, db, backend, playback, scheduler


def test_quarter_and_hourly_triggers(tmp_path: Path) -> None:
    async def run() -> None:
        _cfg, _db, backend, _pb, scheduler = _setup_engine(tmp_path)

        # Quarter chime at 10:15
        fired = await scheduler.evaluate_minute(datetime(2026, 6, 10, 10, 15))
        assert fired is True
        await asyncio.sleep(0.05)
        assert any(c[1] == "westminster_q1.wav" for c in backend.calls)

        # Hourly chime at 14:00 -> Q4 + 2 strikes
        backend.calls.clear()
        fired2 = await scheduler.evaluate_minute(datetime(2026, 6, 10, 14, 0))
        assert fired2 is True
        # Update strike_interval_sec for speed?Wait: 2 strikes with default 2.5s would sleep; let's verify Q4 started
        await asyncio.sleep(0.05)
        assert backend.calls[0][1] == "westminster_q4.wav"
        await _pb.stop("test cleanup")

    asyncio.run(run())


def test_mute_windows_and_silent_profile(tmp_path: Path) -> None:
    async def run() -> None:
        _cfg, db, backend, _pb, scheduler = _setup_engine(tmp_path)

        # Good Friday 2026-04-03 is silent by default
        fired_gf = await scheduler.evaluate_minute(datetime(2026, 4, 3, 12, 0))
        assert fired_gf is False
        assert backend.calls == []

        # Overnight mute window 22:00 -> 07:00
        with db.session() as conn:
            conn.execute(
                """
                INSERT INTO mute_windows (name, enabled, is_recurring, days_of_week, start_time, end_time, created_at)
                VALUES ('Overnight', 1, 1, '0,1,2,3,4,5,6', '22:00', '07:00', ?)
                """,
                (utc_now_iso(),),
            )
        muted, reason = scheduler.is_muted_at(datetime(2026, 6, 10, 23, 30))
        assert muted is True
        assert "Overnight" in (reason or "")

        muted_day, _ = scheduler.is_muted_at(datetime(2026, 6, 10, 10, 0))
        assert muted_day is False

        # Date override mute
        with db.session() as conn:
            conn.execute(
                """
                INSERT INTO calendar_overrides (name, date_mmdd_or_iso, is_annual, override_type, created_at)
                VALUES ('Maintenance', '2026-06-11', 0, 'mute', ?)
                """,
                (utc_now_iso(),),
            )
        assert await scheduler.evaluate_minute(datetime(2026, 6, 11, 12, 15)) is False

        # Master mute flag
        with db.session() as conn:
            set_setting(conn, "master_mute", "true")
        assert await scheduler.evaluate_minute(datetime(2026, 6, 12, 12, 15)) is False

    asyncio.run(run())


def test_priority_preemption(tmp_path: Path) -> None:
    async def run() -> None:
        _cfg, db, backend, pb, _scheduler = _setup_engine(tmp_path, hold_sec=0.4)
        with db.session() as conn:
            q1_id = conn.execute("SELECT id FROM media_items WHERE filename = 'westminster_q1.wav'").fetchone()["id"]
            strike_id = conn.execute("SELECT id FROM media_items WHERE filename = 'hour_strike.wav'").fetchone()["id"]

        # Start low priority quarter chime
        assert await pb.play_media(q1_id, source="clock", priority=Priority.QUARTER) is True
        await asyncio.sleep(0.05)

        # Equal priority should be skipped
        assert await pb.play_media(strike_id, source="clock", priority=Priority.QUARTER) is False

        # Higher priority manual ring preempts
        assert await pb.play_media(strike_id, source="manual", priority=Priority.MANUAL) is True
        await asyncio.sleep(0.05)
        assert backend.stopped >= 1
        assert backend.calls[-1][1] == "hour_strike.wav"
        await pb.stop("cleanup")

    asyncio.run(run())


def test_consolidated_seasonal_schedule_targets(tmp_path: Path) -> None:
    async def run() -> None:
        _cfg, db, backend, _pb, scheduler = _setup_engine(tmp_path)
        with db.session() as conn:
            q1_id = conn.execute("SELECT id FROM media_items WHERE filename = 'westminster_q1.wav'").fetchone()["id"]
            q2_id = conn.execute("SELECT id FROM media_items WHERE filename = 'westminster_q2.wav'").fetchone()["id"]
            q3_id = conn.execute("SELECT id FROM media_items WHERE filename = 'westminster_q3.wav'").fetchone()["id"]
            strike_id = conn.execute("SELECT id FROM media_items WHERE filename = 'hour_strike.wav'").fetchone()["id"]

            cur = conn.execute(
                """
                INSERT INTO schedules (name, enabled, days_of_week, time_hhmm, target_type, target_id, profile_slug, volume, priority, created_at)
                VALUES ('Sunday 10:00 AM Principal Service', 1, '6', '10:00', 'media', ?, 'all', 80, 70, ?)
                """,
                (strike_id, utc_now_iso()),
            )
            sched_id = cur.lastrowid
            assert sched_id is not None
            conn.executemany(
                "INSERT INTO schedule_season_targets (schedule_id, profile_slug, target_type, target_id, volume) VALUES (?, ?, 'media', ?, ?)",
                [
                    (sched_id, "advent", q1_id, 75),
                    (sched_id, "christmas", q2_id, 90),
                    (sched_id, "lent", q3_id, 70),
                ],
            )

        # Advent Sunday 2026-12-06 10:00 -> q1_id, vol 75
        evs_adv = scheduler._collect_due_events(datetime(2026, 12, 6, 10, 0))
        assert evs_adv[0]["target_id"] == q1_id and evs_adv[0]["volume"] == 75

        # Christmas Sunday 2026-12-27 10:00 -> q2_id, vol 90
        evs_xmas = scheduler._collect_due_events(datetime(2026, 12, 27, 10, 0))
        assert evs_xmas[0]["target_id"] == q2_id and evs_xmas[0]["volume"] == 90

        # Lent Sunday 2026-03-01 10:00 -> q3_id, vol 70
        evs_lent = scheduler._collect_due_events(datetime(2026, 3, 1, 10, 0))
        assert evs_lent[0]["target_id"] == q3_id and evs_lent[0]["volume"] == 70

        # Ordinary Time Sunday 2026-07-12 10:00 -> fallback strike_id, vol 80
        evs_ord = scheduler._collect_due_events(datetime(2026, 7, 12, 10, 0))
        assert evs_ord[0]["target_id"] == strike_id and evs_ord[0]["volume"] == 80

        # Good Friday 2026-04-03 remains silent
        assert await scheduler.evaluate_minute(datetime(2026, 4, 3, 10, 0)) is False
        assert backend.calls == []

    asyncio.run(run())
