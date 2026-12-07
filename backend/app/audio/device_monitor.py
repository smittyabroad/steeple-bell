from __future__ import annotations

import asyncio
import contextlib

from ..db import Database, get_all_settings
from .base import AudioDevice, PlaybackManager


class DeviceMonitor:
    """Polls audio devices for FiiO USB DAC hotplug connect/disconnect transitions."""

    def __init__(self, db: Database, playback: PlaybackManager, poll_interval_sec: float = 5.0) -> None:
        self.db = db
        self.playback = playback
        self.poll_interval_sec = poll_interval_sec
        self._task: asyncio.Task[None] | None = None
        self._running = False
        self._last_fiio_id: str | None = None

    async def refresh_once(self) -> tuple[list[AudioDevice], AudioDevice | None]:
        with self.db.session() as conn:
            s = get_all_settings(conn)
        fiio_vid = s.get("fiio_vid", self.playback.config.fiio_vid)
        keepalive = s.get("keepalive_enabled", "false") == "true"
        device_id = s.get("audio_device", "auto")

        devices = await self.playback.backend.list_devices(fiio_vid=fiio_vid)
        fiio = await self.playback.backend.detect_fiio(fiio_vid=fiio_vid)
        self.playback.devices = devices
        self.playback.fiio_device = fiio

        cur_fiio_id = fiio.id if fiio else None
        if cur_fiio_id != self._last_fiio_id:
            if cur_fiio_id is not None:
                self.playback.log_activity(
                    "device",
                    f"FiiO DAC Connected ({fiio.name})",
                    "system",
                    "connected",
                    f"Pinned ALSA device: {cur_fiio_id}",
                )
            elif self._last_fiio_id is not None:
                self.playback.log_activity(
                    "device",
                    "FiiO DAC Disconnected",
                    "system",
                    "disconnected",
                    f"Previous device: {self._last_fiio_id}",
                )
            self._last_fiio_id = cur_fiio_id
            self.playback.broadcast(
                "devices",
                {
                    "devices": [d.to_dict() for d in devices],
                    "fiio": fiio.to_dict() if fiio else None,
                },
            )

        await self.playback.backend.set_keepalive(keepalive, device_id=device_id, fiio_vid=fiio_vid)
        return devices, fiio

    async def start(self) -> None:
        await self.refresh_once()
        self._running = True
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        self._running = False
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        await self.playback.backend.set_keepalive(False)

    async def _loop(self) -> None:
        while self._running:
            await asyncio.sleep(self.poll_interval_sec)
            try:
                await self.refresh_once()
            except Exception:
                pass
