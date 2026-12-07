from __future__ import annotations

import asyncio
import shutil
import tempfile
import wave
from pathlib import Path

from .base import AudioBackend, AudioDevice
from .synth import parse_midi_notes, prepare_wav_with_padding, render_midi_to_wav


class MacOSAudioBackend(AudioBackend):
    """Local macOS playback backend using /usr/bin/afplay and pure-Python synthesis fallback."""

    def __init__(self) -> None:
        self._proc: asyncio.subprocess.Process | None = None

    async def list_devices(self, fiio_vid: str = "2972") -> list[AudioDevice]:
        return [
            AudioDevice(
                id="macos-default",
                name="macOS Default Audio Output (CoreAudio)",
                card_name="CoreAudio",
                is_fiio=False,
                vendor_id=None,
                driver="coreaudio",
            )
        ]

    async def detect_fiio(self, fiio_vid: str = "2972") -> AudioDevice | None:
        return None

    async def _run_afplay(self, path: Path, linear_volume: float) -> None:
        afplay = shutil.which("afplay") or "/usr/bin/afplay"
        self._proc = await asyncio.create_subprocess_exec(
            afplay,
            "-v",
            f"{max(0.0, min(1.0, linear_volume)):.3f}",
            str(path),
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            _out, err = await self._proc.communicate()
            if self._proc.returncode not in (0, None, -15, -9):
                raise RuntimeError(f"afplay failed ({self._proc.returncode}): {err.decode(errors='ignore').strip()}")
        finally:
            self._proc = None

    async def play_audio(
        self,
        path: Path,
        volume: int,
        preroll_ms: int,
        tail_ms: int,
        device_id: str = "auto",
        fiio_vid: str = "2972",
    ) -> None:
        if path.suffix.lower() == ".wav" and (preroll_ms > 0 or tail_ms > 0):
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
                tmp_path = Path(tf.name)
            try:
                await asyncio.to_thread(prepare_wav_with_padding, path, tmp_path, preroll_ms, tail_ms, volume)
                await self._run_afplay(tmp_path, 1.0)
            finally:
                tmp_path.unlink(missing_ok=True)
        else:
            if preroll_ms > 0:
                await asyncio.sleep(preroll_ms / 1000.0)
            await self._run_afplay(path, volume / 100.0)
            if tail_ms > 0:
                await asyncio.sleep(tail_ms / 1000.0)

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
        fluidsynth = shutil.which("fluidsynth")
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
            wav_path = Path(tf.name)
        try:
            if fluidsynth and soundfont_path and soundfont_path.exists():
                proc = await asyncio.create_subprocess_exec(
                    fluidsynth,
                    "-ni",
                    "-F",
                    str(wav_path),
                    "-r",
                    "48000",
                    str(soundfont_path),
                    str(midi_path),
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.PIPE,
                )
                _, err = await proc.communicate()
                if proc.returncode != 0:
                    raise RuntimeError(f"fluidsynth failed: {err.decode(errors='ignore')}")
                await self.play_audio(wav_path, volume, preroll_ms, tail_ms, device_id, fiio_vid)
            else:
                await asyncio.to_thread(render_midi_to_wav, midi_path, wav_path, volume)
                await self.play_audio(wav_path, 100, preroll_ms, tail_ms, device_id, fiio_vid)
        finally:
            wav_path.unlink(missing_ok=True)

    async def stop(self) -> None:
        if self._proc and self._proc.returncode is None:
            try:
                self._proc.terminate()
                await asyncio.wait_for(self._proc.wait(), timeout=1.5)
            except asyncio.TimeoutError:
                self._proc.kill()
            except ProcessLookupError:
                pass
            finally:
                self._proc = None

    async def probe_duration(self, path: Path, kind: str) -> float:
        if kind == "soundfont":
            return 0.0
        if kind == "midi":
            _, dur = await asyncio.to_thread(parse_midi_notes, path)
            return dur
        if path.suffix.lower() == ".wav":
            try:
                with wave.open(str(path), "rb") as wf:
                    frames = wf.getnframes()
                    rate = wf.getframerate() or 48000
                    return round(frames / rate, 2)
            except Exception:
                pass
        afinfo = shutil.which("afinfo") or "/usr/bin/afinfo"
        if Path(afinfo).exists():
            proc = await asyncio.create_subprocess_exec(
                afinfo,
                str(path),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
            out, _ = await proc.communicate()
            for line in out.decode(errors="ignore").splitlines():
                if "estimated duration:" in line:
                    try:
                        return round(float(line.split(":")[1].strip().split()[0]), 2)
                    except ValueError:
                        pass
        return 0.0
