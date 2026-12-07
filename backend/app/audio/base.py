from __future__ import annotations

import asyncio
import json
import random
import sqlite3
import sys
import tempfile
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass
from enum import IntEnum
from pathlib import Path
from typing import Any, AsyncIterator

from ..config import Config
from ..db import Database, get_all_settings, utc_now_iso
from .synth import detect_bell_program, detect_sf2_key_range, remap_midi_to_bells


class Priority(IntEnum):
    QUARTER = 20
    HOURLY = 40
    SCHEDULE = 60
    SPECIAL = 80
    MANUAL = 100


@dataclass
class AudioDevice:
    id: str
    name: str
    card_name: str
    is_fiio: bool
    vendor_id: str | None = None
    driver: str = "alsa"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class PlaybackState:
    playing: bool = False
    title: str = ""
    source: str = ""
    priority: int = 0
    started_at: str | None = None
    duration_sec: float = 0.0
    progress_label: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class AudioBackend(ABC):
    @abstractmethod
    async def list_devices(self, fiio_vid: str = "2972") -> list[AudioDevice]:
        ...

    @abstractmethod
    async def detect_fiio(self, fiio_vid: str = "2972") -> AudioDevice | None:
        ...

    @abstractmethod
    async def play_audio(
        self,
        path: Path,
        volume: int,
        preroll_ms: int,
        tail_ms: int,
        device_id: str = "auto",
        fiio_vid: str = "2972",
    ) -> None:
        ...

    @abstractmethod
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
        ...

    @abstractmethod
    async def stop(self) -> None:
        ...

    @abstractmethod
    async def probe_duration(self, path: Path, kind: str) -> float:
        ...

    async def set_keepalive(self, enabled: bool, device_id: str = "auto", fiio_vid: str = "2972") -> None:
        return None


def create_audio_backend() -> AudioBackend:
    if sys.platform == "darwin":
        from .macos import MacOSAudioBackend

        return MacOSAudioBackend()
    from .linux_alsa import LinuxAlsaBackend

    return LinuxAlsaBackend()


class PlaybackManager:
    def __init__(self, db: Database, config: Config, backend: AudioBackend) -> None:
        self.db = db
        self.config = config
        self.backend = backend
        self.state = PlaybackState()
        self._lock = asyncio.Lock()
        self._current_task: asyncio.Task[None] | None = None
        self._subscribers: set[asyncio.Queue[str]] = set()
        self.devices: list[AudioDevice] = []
        self.fiio_device: AudioDevice | None = None

    def subscribe(self) -> asyncio.Queue[str]:
        q: asyncio.Queue[str] = asyncio.Queue(maxsize=64)
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[str]) -> None:
        self._subscribers.discard(q)

    def broadcast(self, event: str, payload: dict[str, Any]) -> None:
        msg = f"event: {event}\ndata: {json.dumps(payload)}\n\n"
        stale: list[asyncio.Queue[str]] = []
        for q in self._subscribers:
            try:
                q.put_nowait(msg)
            except asyncio.QueueFull:
                stale.append(q)
        for q in stale:
            self._subscribers.discard(q)

    async def sse_stream(self) -> AsyncIterator[str]:
        q = self.subscribe()
        try:
            yield f"event: playback\ndata: {json.dumps(self.state.to_dict())}\n\n"
            while True:
                msg = await q.get()
                yield msg
        finally:
            self.unsubscribe(q)

    def log_activity(
        self,
        event_type: str,
        title: str,
        source: str,
        status: str,
        detail: str = "",
    ) -> None:
        with self.db.session() as conn:
            conn.execute(
                """
                INSERT INTO activity_log (timestamp, event_type, title, source, status, detail)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (utc_now_iso(), event_type, title, source, status, detail),
            )
        self.broadcast(
            "log",
            {
                "timestamp": utc_now_iso(),
                "event_type": event_type,
                "title": title,
                "source": source,
                "status": status,
                "detail": detail,
            },
        )

    def resolve_media_path(self, media_row: Any) -> Path:
        base = self.config.builtin_dir if media_row["is_builtin"] else self.config.media_dir
        return base / media_row["filename"]

    def _get_audio_params(self, event_volume: int | None) -> dict[str, Any]:
        with self.db.session() as conn:
            s = get_all_settings(conn)
            sf_path: Path | None = None
            sf_id = s.get("default_soundfont_id", "")
            if sf_id.isdigit():
                row = conn.execute(
                    "SELECT filename, is_builtin FROM media_items WHERE id = ? AND kind = 'soundfont'",
                    (int(sf_id),),
                ).fetchone()
                if row:
                    cand = self.resolve_media_path(row)
                    if cand.exists():
                        sf_path = cand

        master_vol = int(s.get("master_volume", "80") or "80")
        ev_vol = event_volume if event_volume is not None else 100
        effective_vol = max(0, min(100, int(round(master_vol * (ev_vol / 100.0)))))
        return {
            "master_mute": s.get("master_mute", "false") == "true",
            "effective_volume": effective_vol,
            "device_id": s.get("audio_device", "auto"),
            "fiio_vid": s.get("fiio_vid", self.config.fiio_vid),
            "preroll_ms": int(s.get("preroll_ms", "750") or "750"),
            "tail_ms": int(s.get("tail_ms", "500") or "500"),
            "soundfont_path": sf_path,
            "midi_bell_remap": s.get("midi_bell_remap", "true") == "true",
        }

    async def _play_single_item(self, media_row: Any, params: dict[str, Any], preroll_ms: int, tail_ms: int) -> None:
        path = self.resolve_media_path(media_row)
        if not path.exists():
            raise FileNotFoundError(f"Media file missing: {path}")
        if media_row["kind"] == "midi":
            play_path = path
            tmp_midi: Path | None = None
            if params.get("midi_bell_remap", True):
                sf_for_prog = params["soundfont_path"]
                if sf_for_prog is None:
                    lin_sf = Path("/usr/share/soundfonts/FluidR3_GM.sf2")
                    if lin_sf.exists():
                        sf_for_prog = lin_sf
                prog = detect_bell_program(sf_for_prog)
                key_range = detect_sf2_key_range(sf_for_prog)
                with tempfile.NamedTemporaryFile(suffix=".mid", delete=False) as tf:
                    tmp_midi = Path(tf.name)
                await asyncio.to_thread(remap_midi_to_bells, path, tmp_midi, prog, key_range)
                play_path = tmp_midi
            try:
                await self.backend.play_midi(
                    midi_path=play_path,
                    soundfont_path=params["soundfont_path"],
                    volume=params["effective_volume"],
                    preroll_ms=preroll_ms,
                    tail_ms=tail_ms,
                    device_id=params["device_id"],
                    fiio_vid=params["fiio_vid"],
                )
            finally:
                if tmp_midi is not None:
                    tmp_midi.unlink(missing_ok=True)
        elif media_row["kind"] == "audio":
            await self.backend.play_audio(
                path=path,
                volume=params["effective_volume"],
                preroll_ms=preroll_ms,
                tail_ms=tail_ms,
                device_id=params["device_id"],
                fiio_vid=params["fiio_vid"],
            )
        else:
            raise ValueError(f"Cannot play media kind '{media_row['kind']}'")

    async def start_playback(
        self,
        title: str,
        source: str,
        priority: int,
        event_type: str,
        runner_coro_factory: Any,
        duration_sec: float = 0.0,
    ) -> bool:
        async with self._lock:
            if self.state.playing:
                if priority > self.state.priority:
                    await self._stop_locked(reason=f"Preempted by {title}")
                else:
                    self.log_activity(
                        event_type=event_type,
                        title=title,
                        source=source,
                        status="skipped",
                        detail=f"Busy playing '{self.state.title}' (priority {self.state.priority} >= {priority})",
                    )
                    return False

            self.state = PlaybackState(
                playing=True,
                title=title,
                source=source,
                priority=priority,
                started_at=utc_now_iso(),
                duration_sec=duration_sec,
            )
            self.broadcast("playback", self.state.to_dict())

            async def _run() -> None:
                try:
                    await runner_coro_factory()
                    self.log_activity(event_type=event_type, title=title, source=source, status="played")
                except asyncio.CancelledError:
                    self.log_activity(event_type=event_type, title=title, source=source, status="stopped", detail="Cancelled")
                    raise
                except Exception as exc:
                    self.log_activity(event_type=event_type, title=title, source=source, status="error", detail=str(exc))
                finally:
                    if self.state.title == title and self.state.started_at is not None:
                        self.state = PlaybackState(playing=False)
                        self.broadcast("playback", self.state.to_dict())

            self._current_task = asyncio.create_task(_run())
            return True

    async def _stop_locked(self, reason: str = "Stopped") -> None:
        task = self._current_task
        self._current_task = None
        await self.backend.stop()
        if task and not task.done():
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
        self.state = PlaybackState(playing=False)
        self.broadcast("playback", self.state.to_dict())

    async def stop(self, reason: str = "Stopped by user") -> None:
        async with self._lock:
            was_playing = self.state.playing
            prev_title = self.state.title
            await self._stop_locked(reason=reason)
            if was_playing:
                self.log_activity("control", prev_title or "Playback", "manual", "stopped", reason)

    async def play_media(
        self,
        media_id: int,
        source: str,
        priority: int,
        event_type: str = "ring",
        volume: int | None = None,
    ) -> bool:
        with self.db.session() as conn:
            row = conn.execute("SELECT * FROM media_items WHERE id = ?", (media_id,)).fetchone()
        if not row:
            raise ValueError(f"Media item {media_id} not found")
        params = self._get_audio_params(volume)

        async def _runner() -> None:
            await self._play_single_item(row, params, params["preroll_ms"], params["tail_ms"])

        return await self.start_playback(
            title=row["name"],
            source=source,
            priority=priority,
            event_type=event_type,
            runner_coro_factory=_runner,
            duration_sec=float(row["duration_sec"] or 0.0),
        )

    def resolve_playlist_queue(self, conn: sqlite3.Connection, playlist_id: int) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """Resolve ordered playback tracks for a playlist, applying play_mode and optional lead_in_media_id."""
        pl = conn.execute("SELECT * FROM playlists WHERE id = ?", (playlist_id,)).fetchone()
        if not pl:
            raise ValueError(f"Playlist {playlist_id} not found")
        pl_dict = dict(pl)
        raw_items = conn.execute(
            """
            SELECT pi.gap_sec, m.*
            FROM playlist_items pi
            JOIN media_items m ON m.id = pi.media_id
            WHERE pi.playlist_id = ?
            ORDER BY pi.position ASC, pi.id ASC
            """,
            (playlist_id,),
        ).fetchall()
        items = [dict(it) for it in raw_items]

        lead_in_entry: dict[str, Any] | None = None
        lead_in_id = pl_dict.get("lead_in_media_id")
        if lead_in_id:
            lm = conn.execute("SELECT * FROM media_items WHERE id = ?", (int(lead_in_id),)).fetchone()
            if lm:
                lead_in_entry = dict(lm)
                lead_in_entry["gap_sec"] = float(
                    pl_dict.get("lead_in_gap_sec") if pl_dict.get("lead_in_gap_sec") is not None else 2.0
                )

        if not items and not lead_in_entry:
            raise ValueError("Playlist has no items")

        play_mode = pl_dict.get("play_mode") or "sequential"
        play_count = max(1, min(len(items), int(pl_dict.get("play_count") or 1))) if items else 0
        selected: list[dict[str, Any]] = []
        if items:
            if play_mode == "rotate_one":
                idx = int(pl_dict.get("rotation_index") or 0) % len(items)
                selected = [items[(idx + offset) % len(items)] for offset in range(play_count)]
                next_idx = (idx + play_count) % len(items)
                conn.execute(
                    "UPDATE playlists SET rotation_index = ?, last_played_media_id = ? WHERE id = ?",
                    (next_idx, selected[-1]["id"], playlist_id),
                )
            elif play_mode == "shuffle_one":
                last_id = pl_dict.get("last_played_media_id")
                if last_id is not None and len(items) > 1:
                    pool = [it for it in items if it["id"] != last_id]
                else:
                    pool = list(items)
                if len(pool) >= play_count:
                    selected = random.sample(pool, play_count)
                else:
                    selected = random.sample(pool, len(pool))
                    remainder = [it for it in items if it["id"] not in {s["id"] for s in selected}]
                    selected.extend(remainder[: play_count - len(selected)])
                conn.execute(
                    "UPDATE playlists SET last_played_media_id = ? WHERE id = ?",
                    (selected[-1]["id"], playlist_id),
                )
            elif play_mode == "shuffle_all":
                selected = list(items)
                random.shuffle(selected)
                if selected:
                    conn.execute(
                        "UPDATE playlists SET last_played_media_id = ? WHERE id = ?",
                        (selected[-1]["id"], playlist_id),
                    )
            else:
                selected = list(items)

        queue = ([lead_in_entry] if lead_in_entry else []) + selected
        return pl_dict, queue

    async def play_playlist(
        self,
        playlist_id: int,
        source: str,
        priority: int,
        event_type: str = "playlist",
        volume: int | None = None,
    ) -> bool:
        with self.db.session() as conn:
            pl, items = self.resolve_playlist_queue(conn, playlist_id)

        params = self._get_audio_params(volume)
        total_dur = sum(
            float(it["duration_sec"] or 0.0) + (float(it["gap_sec"] or 0.0) if idx < len(items) - 1 else 0.0)
            for idx, it in enumerate(items)
        )

        async def _runner() -> None:
            for idx, item in enumerate(items):
                pre = params["preroll_ms"] if idx == 0 else 0
                tail = params["tail_ms"] if idx == len(items) - 1 else 0
                self.state.progress_label = f"Track {idx + 1}/{len(items)}: {item['name']}"
                self.broadcast("playback", self.state.to_dict())
                await self._play_single_item(item, params, pre, tail)
                if idx < len(items) - 1 and float(item["gap_sec"] or 0.0) > 0:
                    await asyncio.sleep(float(item["gap_sec"]))

        return await self.start_playback(
            title=pl["name"],
            source=source,
            priority=priority,
            event_type=event_type,
            runner_coro_factory=_runner,
            duration_sec=round(total_dur, 2),
        )

    async def ring_toll(
        self,
        media_id: int,
        count: int,
        interval_sec: float,
        source: str = "manual",
        priority: int = Priority.MANUAL,
        event_type: str = "toll",
        volume: int | None = None,
        title_override: str | None = None,
    ) -> bool:
        with self.db.session() as conn:
            row = conn.execute("SELECT * FROM media_items WHERE id = ?", (media_id,)).fetchone()
        if not row:
            raise ValueError(f"Media item {media_id} not found")
        params = self._get_audio_params(volume)
        title = title_override or f"{row['name']} × {count}"
        est_dur = max(float(row["duration_sec"] or 2.0), interval_sec) * count

        async def _runner() -> None:
            for i in range(count):
                self.state.progress_label = f"Strike {i + 1} of {count}"
                self.broadcast("playback", self.state.to_dict())
                pre = params["preroll_ms"] if i == 0 else 0
                tail = params["tail_ms"] if i == count - 1 else 0
                # Fire strike and wait interval_sec (or finish last strike fully)
                if i < count - 1:
                    t_start = asyncio.get_running_loop().time()
                    await self._play_single_item(row, params, pre, 0)
                    elapsed = asyncio.get_running_loop().time() - t_start
                    remaining = interval_sec - elapsed
                    if remaining > 0:
                        await asyncio.sleep(remaining)
                else:
                    await self._play_single_item(row, params, pre, tail)

        return await self.start_playback(
            title=title,
            source=source,
            priority=priority,
            event_type=event_type,
            runner_coro_factory=_runner,
            duration_sec=round(est_dur, 2),
        )

    async def play_hour_sequence(
        self,
        quarter_media_id: int | None,
        strike_media_id: int | None,
        hour_12: int,
        strike_interval_sec: float,
        volume: int,
        source: str = "scheduler",
    ) -> bool:
        with self.db.session() as conn:
            q_row = (
                conn.execute("SELECT * FROM media_items WHERE id = ?", (quarter_media_id,)).fetchone()
                if quarter_media_id
                else None
            )
            s_row = (
                conn.execute("SELECT * FROM media_items WHERE id = ?", (strike_media_id,)).fetchone()
                if strike_media_id
                else None
            )
        if not q_row and not s_row:
            return False
        params = self._get_audio_params(volume)
        title = f"{hour_12} o'clock Chime & Strikes"

        async def _runner() -> None:
            first = True
            if q_row:
                self.state.progress_label = q_row["name"]
                self.broadcast("playback", self.state.to_dict())
                await self._play_single_item(
                    q_row,
                    params,
                    params["preroll_ms"] if first else 0,
                    params["tail_ms"] if not s_row else 0,
                )
                first = False
                if s_row:
                    await asyncio.sleep(1.0)
            if s_row:
                for i in range(hour_12):
                    self.state.progress_label = f"Hour strike {i + 1} of {hour_12}"
                    self.broadcast("playback", self.state.to_dict())
                    pre = params["preroll_ms"] if first and i == 0 else 0
                    tail = params["tail_ms"] if i == hour_12 - 1 else 0
                    if i < hour_12 - 1:
                        t_start = asyncio.get_running_loop().time()
                        await self._play_single_item(s_row, params, pre, 0)
                        elapsed = asyncio.get_running_loop().time() - t_start
                        if strike_interval_sec - elapsed > 0:
                            await asyncio.sleep(strike_interval_sec - elapsed)
                    else:
                        await self._play_single_item(s_row, params, pre, tail)

        return await self.start_playback(
            title=title,
            source=source,
            priority=Priority.HOURLY,
            event_type="clock",
            runner_coro_factory=_runner,
        )
