from __future__ import annotations

import asyncio
import contextlib
import re
import shutil
from pathlib import Path

from .base import AudioBackend, AudioDevice
from .synth import parse_midi_notes

CARD_LINE_RE = re.compile(r"^\s*(\d+)\s+\[([^\]]+)\]:\s*(.+)$")
DEFAULT_LINUX_SOUNDFONT = Path("/usr/share/soundfonts/FluidR3_GM.sf2")


def read_usb_vendor_id(card_index: int, sys_sound_dir: Path = Path("/sys/class/sound")) -> str | None:
    """Walk parent USB sysfs directories of card<N>/device to find idVendor."""
    dev_link = sys_sound_dir / f"card{card_index}" / "device"
    if not dev_link.exists():
        return None
    try:
        resolved = dev_link.resolve()
    except OSError:
        return None
    for parent in [resolved, *resolved.parents]:
        vid_file = parent / "idVendor"
        if vid_file.is_file():
            try:
                return vid_file.read_text(encoding="utf-8").strip().lower()
            except OSError:
                return None
        if parent == Path("/sys"):
            break
    return None


def parse_proc_asound_cards(
    cards_text: str,
    fiio_vid: str = "2972",
    sys_sound_dir: Path = Path("/sys/class/sound"),
) -> list[AudioDevice]:
    """Parse /proc/asound/cards and pin devices by ALSA card name (plughw:CARD=<name>,DEV=0)."""
    devices: list[AudioDevice] = []
    target_vid = fiio_vid.lower().lstrip("0x")
    lines = cards_text.splitlines()
    i = 0
    while i < len(lines):
        m = CARD_LINE_RE.match(lines[i])
        if m:
            idx = int(m.group(1))
            card_id = m.group(2).strip()
            short_desc = m.group(3).strip()
            long_desc = lines[i + 1].strip() if i + 1 < len(lines) and lines[i + 1].startswith(" ") else short_desc
            vid = read_usb_vendor_id(idx, sys_sound_dir=sys_sound_dir)
            is_fiio = (vid is not None and vid == target_vid) or ("fiio" in (card_id + " " + long_desc).lower())
            devices.append(
                AudioDevice(
                    id=f"plughw:CARD={card_id},DEV=0",
                    name=long_desc or short_desc,
                    card_name=card_id,
                    is_fiio=is_fiio,
                    vendor_id=vid,
                    driver="alsa",
                )
            )
            i += 2
        else:
            i += 1
    return devices


class LinuxAlsaBackend(AudioBackend):
    """Fedora Linux ALSA backend with FiiO USB DAC pinning, pre-roll silence, and FluidSynth MIDI."""

    def __init__(self) -> None:
        self._active_procs: list[asyncio.subprocess.Process] = []
        self._keepalive_proc: asyncio.subprocess.Process | None = None

    async def list_devices(self, fiio_vid: str = "2972") -> list[AudioDevice]:
        cards_file = Path("/proc/asound/cards")
        if not cards_file.exists():
            return []
        text = await asyncio.to_thread(cards_file.read_text, encoding="utf-8", errors="ignore")
        return parse_proc_asound_cards(text, fiio_vid=fiio_vid)

    async def detect_fiio(self, fiio_vid: str = "2972") -> AudioDevice | None:
        for dev in await self.list_devices(fiio_vid=fiio_vid):
            if dev.is_fiio:
                return dev
        return None

    async def _resolve_alsa_device(self, device_id: str, fiio_vid: str) -> str:
        if device_id and device_id != "auto":
            return device_id
        fiio = await self.detect_fiio(fiio_vid=fiio_vid)
        if fiio:
            return fiio.id
        devices = await self.list_devices(fiio_vid=fiio_vid)
        if devices:
            return devices[0].id
        return "default"

    def _build_audio_filter(self, volume: int, preroll_ms: int, tail_ms: int) -> str:
        gain = max(0.0, min(1.0, volume / 100.0))
        filters: list[str] = [f"volume={gain:.3f}"]
        if preroll_ms > 0:
            filters.append(f"adelay={preroll_ms}|{preroll_ms}")
        if tail_ms > 0:
            filters.append(f"apad=pad_dur={tail_ms / 1000.0:.3f}")
        return ",".join(filters)

    async def play_audio(
        self,
        path: Path,
        volume: int,
        preroll_ms: int,
        tail_ms: int,
        device_id: str = "auto",
        fiio_vid: str = "2972",
    ) -> None:
        alsa_dev = await self._resolve_alsa_device(device_id, fiio_vid)
        ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
        aplay = shutil.which("aplay") or "aplay"
        af_filter = self._build_audio_filter(volume, preroll_ms, tail_ms)

        ff_proc = await asyncio.create_subprocess_exec(
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(path),
            "-af",
            af_filter,
            "-ar",
            "48000",
            "-ac",
            "2",
            "-f",
            "s16le",
            "pipe:1",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        ap_proc = await asyncio.create_subprocess_exec(
            aplay,
            "-q",
            "-D",
            alsa_dev,
            "-f",
            "S16_LE",
            "-r",
            "48000",
            "-c",
            "2",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        self._active_procs = [ff_proc, ap_proc]
        try:
            assert ff_proc.stdout is not None and ap_proc.stdin is not None
            while True:
                chunk = await ff_proc.stdout.read(8192)
                if not chunk:
                    break
                ap_proc.stdin.write(chunk)
                await ap_proc.stdin.drain()
            ap_proc.stdin.close()

            _, ff_err = await ff_proc.communicate()
            _, ap_err = await ap_proc.communicate()
            if ff_proc.returncode not in (0, None, -15, -9):
                raise RuntimeError(f"ffmpeg failed: {ff_err.decode(errors='ignore').strip()}")
            if ap_proc.returncode not in (0, None, -15, -9):
                raise RuntimeError(f"aplay ({alsa_dev}) failed: {ap_err.decode(errors='ignore').strip()}")
        finally:
            self._active_procs = []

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
        sf = soundfont_path if (soundfont_path and soundfont_path.exists()) else DEFAULT_LINUX_SOUNDFONT
        if not sf.exists():
            raise FileNotFoundError(f"SoundFont not found ({sf}). Upload a .sf2 SoundFont or install fluid-soundfont-gm.")

        alsa_dev = await self._resolve_alsa_device(device_id, fiio_vid)
        fluidsynth = shutil.which("fluidsynth") or "fluidsynth"
        ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
        aplay = shutil.which("aplay") or "aplay"
        af_filter = self._build_audio_filter(volume, preroll_ms, tail_ms)

        fs_proc = await asyncio.create_subprocess_exec(
            fluidsynth,
            "-ni",
            "-g",
            "0.45",
            "-F",
            "-",
            "-T",
            "raw",
            "-r",
            "48000",
            str(sf),
            str(midi_path),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        ff_proc = await asyncio.create_subprocess_exec(
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "s16le",
            "-ar",
            "48000",
            "-ac",
            "2",
            "-i",
            "pipe:0",
            "-af",
            af_filter,
            "-f",
            "s16le",
            "pipe:1",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        ap_proc = await asyncio.create_subprocess_exec(
            aplay,
            "-q",
            "-D",
            alsa_dev,
            "-f",
            "S16_LE",
            "-r",
            "48000",
            "-c",
            "2",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        self._active_procs = [fs_proc, ff_proc, ap_proc]

        async def pump(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            try:
                while True:
                    chunk = await reader.read(8192)
                    if not chunk:
                        break
                    writer.write(chunk)
                    await writer.drain()
            finally:
                with contextlib.suppress(Exception):
                    writer.close()

        try:
            assert fs_proc.stdout and ff_proc.stdin and ff_proc.stdout and ap_proc.stdin
            await asyncio.gather(
                pump(fs_proc.stdout, ff_proc.stdin),
                pump(ff_proc.stdout, ap_proc.stdin),
            )
            await fs_proc.wait()
            await ff_proc.wait()
            _, ap_err = await ap_proc.communicate()
            if ap_proc.returncode not in (0, None, -15, -9):
                raise RuntimeError(f"aplay ({alsa_dev}) failed: {ap_err.decode(errors='ignore').strip()}")
        finally:
            self._active_procs = []

    async def stop(self) -> None:
        for proc in list(self._active_procs):
            if proc.returncode is None:
                with contextlib.suppress(ProcessLookupError):
                    proc.terminate()
        for proc in list(self._active_procs):
            if proc.returncode is None:
                try:
                    await asyncio.wait_for(proc.wait(), timeout=1.0)
                except asyncio.TimeoutError:
                    with contextlib.suppress(ProcessLookupError):
                        proc.kill()
        self._active_procs = []

    async def set_keepalive(self, enabled: bool, device_id: str = "auto", fiio_vid: str = "2972") -> None:
        if not enabled:
            if self._keepalive_proc and self._keepalive_proc.returncode is None:
                with contextlib.suppress(ProcessLookupError):
                    self._keepalive_proc.terminate()
                    await asyncio.wait_for(self._keepalive_proc.wait(), timeout=1.0)
                self._keepalive_proc = None
            return

        if self._keepalive_proc and self._keepalive_proc.returncode is None:
            return
        alsa_dev = await self._resolve_alsa_device(device_id, fiio_vid)
        aplay = shutil.which("aplay") or "aplay"
        zero_src = Path("/dev/zero")
        if zero_src.exists():
            self._keepalive_proc = await asyncio.create_subprocess_exec(
                aplay,
                "-q",
                "-D",
                alsa_dev,
                "-t",
                "raw",
                "-f",
                "S16_LE",
                "-r",
                "48000",
                "-c",
                "2",
                str(zero_src),
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )

    async def probe_duration(self, path: Path, kind: str) -> float:
        if kind == "soundfont":
            return 0.0
        if kind == "midi":
            _, dur = await asyncio.to_thread(parse_midi_notes, path)
            return dur
        ffprobe = shutil.which("ffprobe")
        if ffprobe:
            proc = await asyncio.create_subprocess_exec(
                ffprobe,
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(path),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
            out, _ = await proc.communicate()
            try:
                return round(float(out.decode().strip()), 2)
            except ValueError:
                pass
        return 0.0
