from __future__ import annotations

import array
import math
import struct
import wave
from dataclasses import dataclass
from pathlib import Path

from ..config import Config
from ..db import Database, utc_now_iso

SAMPLE_RATE = 48000

# Carillon / tubular bell partial ratios, relative amplitudes, and decay rates (1/sec)
BELL_PARTIALS = [
    (0.500, 0.25, 0.55),   # Hum
    (1.000, 1.00, 0.90),   # Prime / Fundamental
    (1.189, 0.55, 1.35),   # Minor third (tierce)
    (1.507, 0.40, 1.65),   # Quint
    (2.000, 0.65, 1.95),   # Nominal
    (2.507, 0.22, 2.75),   # Superquint
    (3.010, 0.16, 3.40),   # Double octave
]

NOTE_FREQS = {
    "G3": 196.00,
    "A3": 220.00,
    "B3": 246.94,
    "C4": 261.63,
    "D4": 293.66,
    "E4": 329.63,
    "F#4": 369.99,
    "G4": 392.00,
    "A4": 440.00,
    "B4": 493.88,
    "C5": 523.25,
    "D5": 587.33,
    "E5": 659.25,
}


def midi_note_to_freq(note: int) -> float:
    return 440.0 * (2.0 ** ((note - 69) / 12.0))


def _synthesize_bell_samples(
    freq: float,
    duration_sec: float,
    amplitude: float = 0.55,
    sample_rate: int = SAMPLE_RATE,
) -> list[float]:
    n_samples = int(duration_sec * sample_rate)
    buf = [0.0] * n_samples
    attack_samples = max(1, int(0.006 * sample_rate))
    release_samples = max(1, int(0.08 * sample_rate))

    for ratio, rel_amp, decay in BELL_PARTIALS:
        partial_freq = freq * ratio
        if partial_freq >= sample_rate * 0.45:
            continue
        omega = 2.0 * math.pi * partial_freq / sample_rate
        decay_per_sample = decay / sample_rate
        # Early exit once partial decays below audible floor
        cutoff = min(n_samples, int(8.5 / decay * sample_rate))
        for i in range(cutoff):
            env = math.exp(-decay_per_sample * i)
            buf[i] += rel_amp * env * math.sin(omega * i)

    # Normalize & apply crisp strike attack + tail fade
    peak = max((abs(x) for x in buf), default=1.0) or 1.0
    scale = amplitude / max(peak, 1.0)
    for i in range(n_samples):
        env = 1.0
        if i < attack_samples:
            env *= i / attack_samples
        if i > n_samples - release_samples:
            env *= max(0.0, (n_samples - i) / release_samples)
        buf[i] = max(-0.98, min(0.98, buf[i] * scale * env))
    return buf


def _mix_bell_sequence(
    notes: list[tuple[float, float, float, float]],
    total_duration_sec: float,
    sample_rate: int = SAMPLE_RATE,
) -> list[float]:
    """notes: list of (start_sec, freq_hz, ring_duration_sec, amplitude)."""
    total_samples = max(1, int(total_duration_sec * sample_rate))
    mix = [0.0] * total_samples
    for start_sec, freq, ring_dur, amp in notes:
        start_idx = int(start_sec * sample_rate)
        if start_idx >= total_samples:
            continue
        bell = _synthesize_bell_samples(freq, ring_dur, amplitude=amp, sample_rate=sample_rate)
        limit = min(len(bell), total_samples - start_idx)
        for i in range(limit):
            mix[start_idx + i] += bell[i]

    peak = max((abs(x) for x in mix), default=1.0)
    if peak > 0.92:
        factor = 0.92 / peak
        mix = [x * factor for x in mix]
    return mix


def write_stereo_wav(path: Path, samples: list[float], sample_rate: int = SAMPLE_RATE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = array.array("h")
    for s in samples:
        val = int(max(-1.0, min(1.0, s)) * 32767.0)
        pcm.append(val)
        pcm.append(val)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm.tobytes())


def prepare_wav_with_padding(
    src_path: Path,
    dst_path: Path,
    preroll_ms: int = 0,
    tail_ms: int = 0,
    volume: int = 100,
) -> None:
    """Create a scaled & padded WAV for local macOS playback."""
    with wave.open(str(src_path), "rb") as rf:
        n_channels = rf.getnchannels()
        sampwidth = rf.getsampwidth()
        framerate = rf.getframerate()
        raw = rf.readframes(rf.getnframes())

    if sampwidth != 2:
        # Non-16-bit WAV: copy directly
        dst_path.write_bytes(src_path.read_bytes())
        return

    gain = max(0.0, min(1.0, volume / 100.0))
    samples = array.array("h")
    samples.frombytes(raw)
    if gain < 0.999:
        for i in range(len(samples)):
            samples[i] = int(samples[i] * gain)

    preroll_frames = max(0, int(framerate * (preroll_ms / 1000.0))) * n_channels
    tail_frames = max(0, int(framerate * (tail_ms / 1000.0))) * n_channels

    out = array.array("h", [0] * preroll_frames)
    out.extend(samples)
    out.extend([0] * tail_frames)

    with wave.open(str(dst_path), "wb") as wf:
        wf.setnchannels(n_channels)
        wf.setsampwidth(2)
        wf.setframerate(framerate)
        wf.writeframes(out.tobytes())


@dataclass
class MidiNoteEvent:
    start_sec: float
    note: int
    velocity: int


def _read_vlq(data: bytes, offset: int) -> tuple[int, int]:
    val = 0
    while offset < len(data):
        b = data[offset]
        offset += 1
        val = (val << 7) | (b & 0x7F)
        if not (b & 0x80):
            break
    return val, offset


def parse_midi_notes(midi_path: Path) -> tuple[list[MidiNoteEvent], float]:
    """Parse Standard MIDI File into timed note-on events and total duration."""
    data = midi_path.read_bytes()
    if len(data) < 14 or data[0:4] != b"MThd":
        raise ValueError("Invalid MIDI header")

    header_len = struct.unpack(">I", data[4:8])[0]
    _fmt, n_tracks, division = struct.unpack(">HHH", data[8:14])
    if division & 0x8000:
        ticks_per_beat = 480
    else:
        ticks_per_beat = max(1, division)

    offset = 8 + header_len
    tempo_us = 500_000  # 120 BPM default
    events: list[MidiNoteEvent] = []
    max_sec = 0.0

    # Collect raw events across tracks with tick timestamps for tempo mapping
    tempo_changes: list[tuple[int, int]] = [(0, tempo_us)]
    raw_notes: list[tuple[int, int, int]] = []  # (tick, note, vel)
    max_tick = 0

    for _ in range(n_tracks):
        if offset + 8 > len(data) or data[offset:offset + 4] != b"MTrk":
            break
        track_len = struct.unpack(">I", data[offset + 4:offset + 8])[0]
        track_end = min(len(data), offset + 8 + track_len)
        pos = offset + 8
        tick = 0
        running_status = 0

        while pos < track_end:
            delta, pos = _read_vlq(data, pos)
            tick += delta
            if tick > max_tick:
                max_tick = tick
            if pos >= track_end:
                break

            status = data[pos]
            if status < 0x80:
                status = running_status
            else:
                pos += 1
                if status < 0xF0:
                    running_status = status

            if status == 0xFF:
                if pos >= track_end:
                    break
                meta_type = data[pos]
                pos += 1
                meta_len, pos = _read_vlq(data, pos)
                meta_data = data[pos:pos + meta_len]
                pos += meta_len
                if meta_type == 0x51 and len(meta_data) == 3:
                    us = (meta_data[0] << 16) | (meta_data[1] << 8) | meta_data[2]
                    tempo_changes.append((tick, us))
            elif status in (0xF0, 0xF7):
                sysex_len, pos = _read_vlq(data, pos)
                pos += sysex_len
            else:
                msg_type = status & 0xF0
                if msg_type in (0xC0, 0xD0):
                    pos += 1
                else:
                    if pos + 1 >= track_end:
                        break
                    d1 = data[pos]
                    d2 = data[pos + 1]
                    pos += 2
                    if msg_type == 0x90 and d2 > 0:
                        raw_notes.append((tick, d1, d2))

        offset = track_end

    tempo_changes.sort(key=lambda x: x[0])

    def tick_to_sec(target_tick: int) -> float:
        cur_tick = 0
        cur_us = 500_000
        acc_sec = 0.0
        for ch_tick, ch_us in tempo_changes:
            if ch_tick >= target_tick:
                break
            if ch_tick > cur_tick:
                acc_sec += ((ch_tick - cur_tick) / ticks_per_beat) * (cur_us / 1_000_000.0)
                cur_tick = ch_tick
            cur_us = ch_us
        acc_sec += ((target_tick - cur_tick) / ticks_per_beat) * (cur_us / 1_000_000.0)
        return acc_sec

    for tick, note, vel in raw_notes:
        t = tick_to_sec(tick)
        events.append(MidiNoteEvent(start_sec=t, note=note, velocity=vel))
        if t > max_sec:
            max_sec = t

    end_sec = max(max_sec + 2.5, tick_to_sec(max_tick) + 1.5)
    return events, round(end_sec, 2)


def render_midi_to_wav(midi_path: Path, wav_path: Path, volume: int = 100) -> float:
    events, total_sec = parse_midi_notes(midi_path)
    gain = max(0.0, min(1.0, volume / 100.0))
    notes = [
        (ev.start_sec, midi_note_to_freq(ev.note), 3.2, 0.55 * (ev.velocity / 127.0) * gain)
        for ev in events
    ]
    samples = _mix_bell_sequence(notes, total_sec)
    write_stereo_wav(wav_path, samples)
    return total_sec


def _encode_vlq(value: int) -> bytes:
    parts = [value & 0x7F]
    value >>= 7
    while value:
        parts.append((value & 0x7F) | 0x80)
        value >>= 7
    return bytes(reversed(parts))


def write_simple_midi(path: Path, notes: list[tuple[float, int, int]], bpm: int = 92) -> None:
    """Write a single-track SMF (format 0) using Tubular Bells program 14."""
    ticks_per_beat = 480
    us_per_beat = int(60_000_000 / bpm)
    sec_per_tick = (us_per_beat / 1_000_000.0) / ticks_per_beat

    events: list[tuple[int, bytes]] = [
        (0, bytes([0xFF, 0x51, 0x03]) + us_per_beat.to_bytes(3, "big")),
        (0, bytes([0xC0, 14])),  # GM Tubular Bells
    ]
    for start_sec, note, velocity in notes:
        on_tick = int(round(start_sec / sec_per_tick))
        off_tick = on_tick + int(round(0.9 / sec_per_tick))
        events.append((on_tick, bytes([0x90, note & 0x7F, velocity & 0x7F])))
        events.append((off_tick, bytes([0x80, note & 0x7F, 0])))

    events.sort(key=lambda x: x[0])
    track_bytes = bytearray()
    last_tick = 0
    for tick, payload in events:
        delta = max(0, tick - last_tick)
        last_tick = tick
        track_bytes.extend(_encode_vlq(delta))
        track_bytes.extend(payload)
    track_bytes.extend(b"\x00\xFF\x2F\x00")  # End of track

    header = b"MThd" + struct.pack(">IHHH", 6, 0, 1, ticks_per_beat)
    track = b"MTrk" + struct.pack(">I", len(track_bytes)) + bytes(track_bytes)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(header + track)


def detect_bell_program(soundfont_path: Path | None) -> int:
    """Detect the best bell preset number in a SoundFont (.sf2), defaulting to GM 14 (Tubular Bells)."""
    if not soundfont_path or not soundfont_path.is_file():
        return 14
    try:
        data = soundfont_path.read_bytes()
    except OSError:
        return 14
    idx = data.find(b"phdr")
    if idx < 0 or idx + 8 > len(data):
        return 14
    sz = struct.unpack("<I", data[idx + 4 : idx + 8])[0]
    presets: list[tuple[str, int, int]] = []
    for off in range(idx + 8, min(len(data), idx + 8 + sz), 38):
        if off + 24 > len(data):
            break
        raw_name, preset, bank = struct.unpack("<20sHH", data[off : off + 24])
        name = raw_name.split(b"\x00")[0].decode(errors="ignore").strip()
        if name == "EOP":
            continue
        presets.append((name, bank, preset))
    if not presets:
        return 14
    # Single-instrument bell SF2 (e.g., the FreePats CC0 TubularBells SF2 uses bank 0 preset 0)
    if len(presets) <= 3:
        for _name, bank, preset in presets:
            if bank == 0:
                return preset
        return presets[0][2]
    # General MIDI SF2: check if preset 14 exists on bank 0
    for _name, bank, preset in presets:
        if bank == 0 and preset == 14:
            return 14
    # Multi-preset non-GM SoundFont fallback: first bank 0 preset
    for _name, bank, preset in presets:
        if bank == 0:
            return preset
    return presets[0][2]


def detect_sf2_key_range(soundfont_path: Path | None) -> tuple[int, int]:
    """Return the covered MIDI key range (min_key, max_key) from an SF2's instrument generators."""
    if not soundfont_path or not soundfont_path.is_file():
        return (0, 127)
    try:
        data = soundfont_path.read_bytes()
    except OSError:
        return (0, 127)
    idx = data.find(b"igen")
    if idx < 0 or idx + 8 > len(data):
        return (0, 127)
    sz = struct.unpack("<I", data[idx + 4 : idx + 8])[0]
    lo, hi = 127, 0
    found = False
    for off in range(idx + 8, min(len(data), idx + 8 + sz), 4):
        if off + 4 > len(data):
            break
        op, val = struct.unpack("<HH", data[off : off + 4])
        if op == 43:  # keyRange
            k_lo = val & 0xFF
            k_hi = (val >> 8) & 0xFF
            if 0 <= k_lo <= k_hi <= 127:
                lo = min(lo, k_lo)
                hi = max(hi, k_hi)
                found = True
    if not found or lo > hi:
        return (0, 127)
    return (lo, hi)


def _fold_note_into_range(note: int, key_range: tuple[int, int] | None) -> int:
    if not key_range:
        return note
    lo, hi = key_range
    if lo <= 0 and hi >= 127:
        return note
    if lo > hi:
        return note
    n = note
    while n < lo and n + 12 <= hi:
        n += 12
    while n > hi and n - 12 >= lo:
        n -= 12
    # If range is narrower than an octave and note still misses, shift toward nearest boundary
    while n < lo:
        n += 12
    while n > hi:
        n -= 12
    return max(lo, min(hi, n))


def remap_midi_to_bells(
    src_path: Path,
    dst_path: Path,
    program: int = 14,
    key_range: tuple[int, int] | None = None,
) -> None:
    """Copy an SMF file while remapping all non-percussion channels to the target bell program and key range."""
    data = src_path.read_bytes()
    if len(data) < 14 or data[0:4] != b"MThd":
        dst_path.write_bytes(data)
        return

    header_len = struct.unpack(">I", data[4:8])[0]
    out = bytearray(data[: 8 + header_len])
    _fmt, n_tracks, _div = struct.unpack(">HHH", data[8:14])
    offset = 8 + header_len
    prog = program & 0x7F

    for _ in range(n_tracks):
        if offset + 8 > len(data) or data[offset : offset + 4] != b"MTrk":
            break
        track_len = struct.unpack(">I", data[offset + 4 : offset + 8])[0]
        track_end = min(len(data), offset + 8 + track_len)
        track_buf = bytearray(data[offset + 8 : track_end])

        pos = 0
        running_status = 0
        channels_used: set[int] = set()

        while pos < len(track_buf):
            _delta, pos = _read_vlq(track_buf, pos)
            if pos >= len(track_buf):
                break
            status = track_buf[pos]
            if status < 0x80:
                status = running_status
            else:
                pos += 1
                if status < 0xF0:
                    running_status = status

            if status == 0xFF:
                if pos >= len(track_buf):
                    break
                pos += 1
                meta_len, pos = _read_vlq(track_buf, pos)
                pos += meta_len
            elif status in (0xF0, 0xF7):
                sysex_len, pos = _read_vlq(track_buf, pos)
                pos += sysex_len
            else:
                msg_type = status & 0xF0
                ch = status & 0x0F
                if msg_type in (0xC0, 0xD0):
                    if pos < len(track_buf):
                        if msg_type == 0xC0 and ch != 9:
                            track_buf[pos] = prog
                            channels_used.add(ch)
                        pos += 1
                else:
                    if pos + 1 >= len(track_buf):
                        break
                    if ch != 9 and msg_type in (0x80, 0x90, 0xA0):
                        track_buf[pos] = _fold_note_into_range(track_buf[pos], key_range) & 0x7F
                    if ch != 9 and msg_type in (0x80, 0x90, 0xB0):
                        channels_used.add(ch)
                    pos += 2

        prefix = bytearray()
        for ch in sorted(channels_used):
            prefix.extend(bytes([0x00, 0xC0 | ch, prog]))
        new_track = prefix + track_buf
        out.extend(b"MTrk")
        out.extend(struct.pack(">I", len(new_track)))
        out.extend(new_track)
        offset = track_end

    if offset < len(data):
        out.extend(data[offset:])
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    dst_path.write_bytes(bytes(out))


def seed_builtin_assets(db: Database, config: Config) -> None:
    """Generate built-in carillon WAV & MIDI assets and seed initial DB records."""
    bdir = config.builtin_dir
    bdir.mkdir(parents=True, exist_ok=True)

    # Westminster quarters in key of C (notes: E4, D4, C4, G3)
    phrase_a = [("E4", 0.0), ("D4", 0.65), ("C4", 1.30), ("G3", 1.95)]
    phrase_b = [("C4", 0.0), ("D4", 0.65), ("E4", 1.30), ("C4", 1.95)]
    phrase_c = [("C4", 0.0), ("E4", 0.65), ("D4", 1.30), ("G3", 1.95)]
    phrase_d = [("G3", 0.0), ("D4", 0.65), ("E4", 1.30), ("C4", 1.95)]

    def build_quarter(phrases: list[list[tuple[str, float]]], filename: str) -> float:
        out = bdir / filename
        notes: list[tuple[float, float, float, float]] = []
        offset = 0.0
        for ph in phrases:
            for n_name, t in ph:
                notes.append((offset + t, NOTE_FREQS[n_name], 3.2, 0.6))
            offset += 3.1
        total = offset + 1.8
        if not out.exists():
            samples = _mix_bell_sequence(notes, total)
            write_stereo_wav(out, samples)
        return round(total, 2)

    q1_dur = build_quarter([phrase_a], "westminster_q1.wav")
    q2_dur = build_quarter([phrase_b, phrase_c], "westminster_q2.wav")
    q3_dur = build_quarter([phrase_d, phrase_a, phrase_b], "westminster_q3.wav")
    q4_dur = build_quarter([phrase_c, phrase_d, phrase_a, phrase_b], "westminster_q4.wav")

    strike_path = bdir / "hour_strike.wav"
    if not strike_path.exists():
        write_stereo_wav(strike_path, _mix_bell_sequence([(0.0, NOTE_FREQS["C4"], 4.0, 0.72)], 4.0))

    funeral_path = bdir / "funeral_toll.wav"
    if not funeral_path.exists():
        write_stereo_wav(funeral_path, _mix_bell_sequence([(0.0, NOTE_FREQS["G3"], 4.8, 0.75)], 4.8))

    test_path = bdir / "test_bell.wav"
    if not test_path.exists():
        write_stereo_wav(
            test_path,
            _mix_bell_sequence(
                [(0.0, NOTE_FREQS["E4"], 2.8, 0.65), (0.6, NOTE_FREQS["G4"], 3.0, 0.65)],
                3.6,
            ),
        )

    angelus_path = bdir / "angelus_peal.mid"
    if not angelus_path.exists():
        # Traditional 3-3-3 + 9-bell peal pattern (abbreviated spacing for brisk playback)
        midi_notes: list[tuple[float, int, int]] = []
        t = 0.0
        for _group in range(3):
            for _ in range(3):
                midi_notes.append((t, 64, 105))  # E4
                t += 1.0
            t += 1.6
        for i in range(9):
            midi_notes.append((t, 64 if i % 2 == 0 else 67, 110))
            t += 0.75
        write_simple_midi(angelus_path, midi_notes, bpm=96)
    _, angelus_dur = parse_midi_notes(angelus_path)

    builtin_specs = [
        ("Westminster Quarter 1 (:15)", "westminster_q1.wav", "audio", "Quarter Chime", q1_dur),
        ("Westminster Quarter 2 (:30)", "westminster_q2.wav", "audio", "Quarter Chime", q2_dur),
        ("Westminster Quarter 3 (:45)", "westminster_q3.wav", "audio", "Quarter Chime", q3_dur),
        ("Westminster Quarter 4 (:00)", "westminster_q4.wav", "audio", "Quarter Chime", q4_dur),
        ("Hour Strike (C4 Bell)", "hour_strike.wav", "audio", "Strike", 4.0),
        ("Solemn Toll (G3 Bell)", "funeral_toll.wav", "audio", "Strike", 4.8),
        ("DAC Test Bell", "test_bell.wav", "audio", "Other", 3.6),
        ("Angelus Peal (MIDI)", "angelus_peal.mid", "midi", "Liturgical", angelus_dur),
    ]

    with db.session() as conn:
        count = conn.execute("SELECT COUNT(*) AS c FROM media_items").fetchone()["c"]
        if count > 0:
            return

        now = utc_now_iso()
        ids: dict[str, int] = {}
        for name, filename, kind, category, dur in builtin_specs:
            cur = conn.execute(
                """
                INSERT INTO media_items (name, filename, kind, category, duration_sec, is_builtin, created_at)
                VALUES (?, ?, ?, ?, ?, 1, ?)
                """,
                (name, filename, kind, category, dur, now),
            )
            assert cur.lastrowid is not None
            ids[filename] = cur.lastrowid

        conn.execute(
            """
            UPDATE clock_config
            SET q1_media_id = ?, q2_media_id = ?, q3_media_id = ?, q4_media_id = ?, strike_media_id = ?
            WHERE id = 1
            """,
            (
                ids["westminster_q1.wav"],
                ids["westminster_q2.wav"],
                ids["westminster_q3.wav"],
                ids["westminster_q4.wav"],
                ids["hour_strike.wav"],
            ),
        )

        # Default Quick-Ring buttons
        quick_defaults = [
            ("Angelus Peal", "bell", "media", ids["angelus_peal.mid"], 1, 3.0, 85, 0),
            ("Westminster Full", "clock", "media", ids["westminster_q4.wav"], 1, 3.0, 80, 1),
            ("3x Call to Worship", "sparkles", "toll", ids["hour_strike.wav"], 3, 2.5, 85, 2),
            ("12x Funeral Toll", "moon", "toll", ids["funeral_toll.wav"], 12, 4.0, 75, 3),
        ]
        for qname, icon, ttype, tid, tcount, tint, vol, pos in quick_defaults:
            conn.execute(
                """
                INSERT INTO quick_rings (name, icon, target_type, target_id, toll_count, toll_interval_sec, volume, position)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (qname, icon, ttype, tid, tcount, tint, vol, pos),
            )
