#!/usr/bin/env python3
"""Build CC0 1.0 SoundFont (.sf2) instruments from Versilian Community Sample Library (VCSL)."""

from __future__ import annotations

import array
import json
import math
import re
import struct
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

VCSL_API_BASE = "https://api.github.com/repos/sgossner/VCSL/contents/"
VCSL_RAW_BASE = "https://raw.githubusercontent.com/sgossner/VCSL/master/"
VCSL_LICENSE_URL = "https://raw.githubusercontent.com/sgossner/VCSL/master/LICENSE"

NOTE_OFFSETS = {
    "C": 0,
    "C#": 1,
    "DB": 1,
    "D": 2,
    "D#": 3,
    "EB": 3,
    "E": 4,
    "F": 5,
    "F#": 6,
    "GB": 6,
    "G": 7,
    "G#": 8,
    "AB": 8,
    "A": 9,
    "A#": 10,
    "BB": 10,
    "B": 11,
}


def note_name_to_midi(name: str) -> int:
    m = re.match(r"^([A-Ga-g][#bB]?)(-?\d+)$", name.strip())
    if not m:
        raise ValueError(f"Unrecognized note name: {name!r}")
    pitch = m.group(1).upper()
    octave = int(m.group(2))
    return (octave + 1) * 12 + NOTE_OFFSETS[pitch]


def read_wav_mono_i16(path: Path, trim_silence: bool = True, normalize_peak: float = 0.88) -> tuple[array.array, int]:
    """Read a 16-bit or 24-bit PCM WAV, downmix to mono int16, trim leading silence."""
    data = path.read_bytes()
    if data[0:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise ValueError(f"Not a valid WAVE file: {path}")

    pos = 12
    fmt_info = None
    pcm_bytes = b""
    while pos + 8 <= len(data):
        cid = data[pos : pos + 4]
        csz = struct.unpack("<I", data[pos + 4 : pos + 8])[0]
        body = data[pos + 8 : pos + 8 + csz]
        if cid == b"fmt ":
            fmt_info = struct.unpack("<HHIIHH", body[:16])
        elif cid == b"data":
            pcm_bytes = body
        pos += 8 + csz + (csz & 1)

    if fmt_info is None or not pcm_bytes:
        raise ValueError(f"Missing fmt or data chunk in {path}")

    audio_fmt, channels, sample_rate, _byte_rate, block_align, bits_per_sample = fmt_info
    if audio_fmt != 1 or bits_per_sample not in (16, 24):
        raise ValueError(f"Unsupported WAV format fmt={audio_fmt} bps={bits_per_sample} in {path}")

    n_frames = len(pcm_bytes) // block_align
    floats: list[float] = [0.0] * n_frames

    if bits_per_sample == 16:
        samples = array.array("h")
        samples.frombytes(pcm_bytes[: n_frames * block_align])
        if channels == 1:
            floats = [s / 32768.0 for s in samples]
        else:
            for i in range(n_frames):
                acc = 0.0
                base = i * channels
                for c in range(channels):
                    acc += samples[base + c]
                floats[i] = (acc / channels) / 32768.0
    else:
        # 24-bit signed little-endian PCM
        mv = memoryview(pcm_bytes)
        scale = 1.0 / 8388608.0
        for i in range(n_frames):
            acc = 0.0
            base = i * block_align
            for c in range(channels):
                off = base + c * 3
                val = mv[off] | (mv[off + 1] << 8) | (mv[off + 2] << 16)
                if val & 0x800000:
                    val -= 0x1000000
                acc += val
            floats[i] = (acc / channels) * scale

    if trim_silence and floats:
        peak = max(abs(x) for x in floats)
        thresh = max(1e-4, peak * 0.002)
        first_idx = 0
        for i, v in enumerate(floats):
            if abs(v) >= thresh:
                first_idx = i
                break
        pre_roll = int(sample_rate * 0.003)
        start_idx = max(0, first_idx - pre_roll)
        # Also trim trailing near-silence below -65dB keeping 0.3s tail
        last_idx = len(floats)
        tail_thresh = max(1e-4, peak * 0.0005)
        for i in range(len(floats) - 1, start_idx, -1):
            if abs(floats[i]) >= tail_thresh:
                last_idx = min(len(floats), i + int(sample_rate * 0.3))
                break
        floats = floats[start_idx:last_idx]

    peak = max((abs(x) for x in floats), default=1.0) or 1.0
    if normalize_peak > 0 and peak > 0.002:
        gain = normalize_peak / peak
        # Limit gain so quiet hits aren't boosted into noise floor
        gain = min(gain, 20.0)
        floats = [max(-0.99, min(0.99, x * gain)) for x in floats]

    out = array.array("h", (int(round(max(-1.0, min(1.0, x)) * 32767.0)) for x in floats))
    return out, sample_rate


@dataclass
class SampleZone:
    name: str
    root_midi: int
    vel_low: int
    vel_high: int
    pcm: array.array
    sample_rate: int
    key_low: int = 0
    key_high: int = 127


def _pad_even(b: bytes) -> bytes:
    return b + (b"\x00" if len(b) % 2 else b"")


def _chunk(tag: bytes, payload: bytes) -> bytes:
    padded = _pad_even(payload)
    return tag + struct.pack("<I", len(padded)) + padded


def _list_chunk(list_type: bytes, subchunks: list[bytes]) -> bytes:
    payload = list_type + b"".join(subchunks)
    return b"LIST" + struct.pack("<I", len(payload)) + payload


def _fixed_str(s: str, length: int = 20) -> bytes:
    b = s.encode("ascii", errors="ignore")[: length - 1]
    return b + b"\x00" * (length - len(b))


def assign_key_ranges(zones: list[SampleZone]) -> None:
    """Assign contiguous non-overlapping key ranges per velocity layer."""
    layers: dict[tuple[int, int], list[SampleZone]] = {}
    for z in zones:
        layers.setdefault((z.vel_low, z.vel_high), []).append(z)
    for (_vl, _vh), grp in layers.items():
        grp.sort(key=lambda z: z.root_midi)
        for idx, z in enumerate(grp):
            if idx == 0:
                z.key_low = 0
            else:
                prev_root = grp[idx - 1].root_midi
                z.key_low = (prev_root + z.root_midi) // 2 + 1
            if idx == len(grp) - 1:
                z.key_high = 127
            else:
                next_root = grp[idx + 1].root_midi
                z.key_high = (z.root_midi + next_root) // 2


def write_sf2(
    out_path: Path,
    bank_name: str,
    preset_name: str,
    zones: list[SampleZone],
    release_timecents: int = 2400,
    decay_timecents: int = 4200,
) -> None:
    """Write a SoundFont 2.01 file with a single preset at bank 0, preset 0."""
    assign_key_ranges(zones)

    # 1. INFO list
    info_chunks = [
        _chunk(b"ifil", struct.pack("<HH", 2, 1)),
        _chunk(b"isng", b"EMU8000\x00"),
        _chunk(b"INAM", bank_name.encode("ascii", errors="ignore") + b"\x00"),
        _chunk(b"ICOP", b"CC0 1.0 Universal (Versilian Community Sample Library)\x00"),
        _chunk(b"ISFT", b"Steeple Bell Co. VCSL SF2 Builder\x00"),
    ]
    info_list = _list_chunk(b"INFO", info_chunks)

    # 2. sdta list (all mono int16 samples concatenated, each followed by 46 zero samples)
    smpl_arr = array.array("h")
    shdr_records: list[bytes] = []
    zeros_46 = array.array("h", [0] * 46)

    for z in zones:
        start_pt = len(smpl_arr)
        smpl_arr.extend(z.pcm)
        end_pt = len(smpl_arr)
        smpl_arr.extend(zeros_46)
        shdr_records.append(
            struct.pack(
                "<20sIIIIIBbHH",
                _fixed_str(z.name, 20),
                start_pt,
                end_pt,
                start_pt,
                start_pt,
                z.sample_rate,
                z.root_midi,
                0,
                0,
                1,  # monoSample
            )
        )
    shdr_records.append(struct.pack("<20sIIIIIBbHH", _fixed_str("EOS", 20), 0, 0, 0, 0, 0, 0, 0, 0, 0))
    sdta_list = _list_chunk(b"sdta", [_chunk(b"smpl", smpl_arr.tobytes())])

    # 3. pdta list
    # Preset header: 1 preset + EOP
    phdr_data = b"".join(
        [
            struct.pack("<20sHHHIII", _fixed_str(preset_name, 20), 0, 0, 0, 0, 0, 0),
            struct.pack("<20sHHHIII", _fixed_str("EOP", 20), 0, 0, 1, 0, 0, 0),
        ]
    )
    pbag_data = b"".join([struct.pack("<HH", 0, 0), struct.pack("<HH", 1, 0)])
    pmod_data = struct.pack("<HHhHH", 0, 0, 0, 0, 0)
    # oper 41 = instrument 0
    pgen_data = b"".join([struct.pack("<HH", 41, 0), struct.pack("<HH", 0, 0)])

    # Instrument: 1 instrument + EOI
    # Global ibag + 1 zone ibag per SampleZone + terminal ibag
    ibag_records: list[bytes] = []
    igen_records: list[bytes] = []

    # Global zone: decayVolEnv (36), releaseVolEnv (38)
    ibag_records.append(struct.pack("<HH", 0, 0))
    igen_records.append(struct.pack("<Hh", 36, decay_timecents))
    igen_records.append(struct.pack("<Hh", 38, release_timecents))

    for sample_idx, z in enumerate(zones):
        ibag_records.append(struct.pack("<HH", len(igen_records), 0))
        # keyRange (43): lo, hi
        igen_records.append(struct.pack("<HBB", 43, z.key_low, z.key_high))
        # velRange (44): lo, hi
        igen_records.append(struct.pack("<HBB", 44, z.vel_low, z.vel_high))
        # overridingRootKey (58)
        igen_records.append(struct.pack("<HH", 58, z.root_midi))
        # sampleID (53) - MUST be last generator in zone
        igen_records.append(struct.pack("<HH", 53, sample_idx))

    # Terminal ibag & igen
    ibag_records.append(struct.pack("<HH", len(igen_records), 0))
    igen_records.append(struct.pack("<HH", 0, 0))

    inst_data = b"".join(
        [
            struct.pack("<20sH", _fixed_str(preset_name, 20), 0),
            struct.pack("<20sH", _fixed_str("EOI", 20), len(ibag_records) - 1),
        ]
    )
    imod_data = struct.pack("<HHhHH", 0, 0, 0, 0, 0)

    pdta_list = _list_chunk(
        b"pdta",
        [
            _chunk(b"phdr", phdr_data),
            _chunk(b"pbag", pbag_data),
            _chunk(b"pmod", pmod_data),
            _chunk(b"pgen", pgen_data),
            _chunk(b"inst", inst_data),
            _chunk(b"ibag", b"".join(ibag_records)),
            _chunk(b"imod", imod_data),
            _chunk(b"igen", b"".join(igen_records)),
            _chunk(b"shdr", b"".join(shdr_records)),
        ],
    )

    body = b"sfbk" + info_list + sdta_list + pdta_list
    riff = b"RIFF" + struct.pack("<I", len(body)) + body
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(riff)


def fetch_github_dir(repo_subpath: str) -> list[dict]:
    encoded = "/".join(urllib.parse.quote(seg) for seg in repo_subpath.split("/"))
    url = VCSL_API_BASE + encoded
    req = urllib.request.Request(url, headers={"User-Agent": "SteepleBell-AssetBuilder/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def download_cached(url: str, cache_path: Path) -> Path:
    if cache_path.exists() and cache_path.stat().st_size > 1000:
        return cache_path
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "SteepleBell-AssetBuilder/1.0"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        cache_path.write_bytes(resp.read())
    return cache_path


def build_tubular_bells_2(cache_dir: Path, out_path: Path) -> None:
    subpath = "Idiophones/Struck Idiophones/Tubular Bells 2"
    items = fetch_github_dir(subpath)
    zones: list[SampleZone] = []
    for it in items:
        name = it["name"]
        m = re.match(r"^TB_hit_([A-G]#?\d+)_v(\d+)_\d+\.wav$", name)
        if not m:
            continue
        note_str, vel_tier = m.group(1), int(m.group(2))
        wav = download_cached(it["download_url"], cache_dir / "tb2" / name)
        pcm, sr = read_wav_mono_i16(wav, normalize_peak=0.82 if vel_tier == 2 else 0.92)
        vl, vh = (0, 79) if vel_tier == 2 else (80, 127)
        zones.append(SampleZone(name=f"TB2_{note_str}_v{vel_tier}", root_midi=note_name_to_midi(note_str), vel_low=vl, vel_high=vh, pcm=pcm, sample_rate=sr))
    write_sf2(out_path, "VCSL Cathedral Tubular Bells II", "Cathedral Bells II", zones, release_timecents=2800, decay_timecents=4600)
    print(f"Built {out_path.name} ({len(zones)} zones, {out_path.stat().st_size // 1024} KB)")


def build_hand_chimes(cache_dir: Path, out_path: Path) -> None:
    subpath = "Idiophones/Struck Idiophones/Hand Chimes"
    items = fetch_github_dir(subpath)
    zones: list[SampleZone] = []
    for it in items:
        name = it["name"]
        m = re.match(r"^sus_([A-G]#?\d+)_r\d+_main\.wav$", name)
        if not m:
            continue
        note_str = m.group(1)
        wav = download_cached(it["download_url"], cache_dir / "handchimes" / name)
        pcm, sr = read_wav_mono_i16(wav, normalize_peak=0.88)
        zones.append(SampleZone(name=f"HC_{note_str}", root_midi=note_name_to_midi(note_str), vel_low=0, vel_high=127, pcm=pcm, sample_rate=sr))
    write_sf2(out_path, "VCSL Choir Handchimes", "Choir Handchimes", zones, release_timecents=2600, decay_timecents=4200)
    print(f"Built {out_path.name} ({len(zones)} zones, {out_path.stat().st_size // 1024} KB)")


def build_glockenspiel(cache_dir: Path, out_path: Path) -> None:
    subpath = "Idiophones/Struck Idiophones/Glockenspiel"
    items = fetch_github_dir(subpath)
    zones: list[SampleZone] = []
    vel_map = {"soft": (0, 54, 0.72), "medium": (55, 94, 0.84), "loud": (95, 127, 0.92)}
    for it in items:
        name = it["name"]
        m = re.match(r"^glock_(soft|medium|loud)_([A-G]#?\d+)_\d+\.wav$", name)
        if not m:
            continue
        tier, note_str = m.group(1), m.group(2)
        vl, vh, norm = vel_map[tier]
        wav = download_cached(it["download_url"], cache_dir / "glock" / name)
        pcm, sr = read_wav_mono_i16(wav, normalize_peak=norm)
        zones.append(SampleZone(name=f"GL_{note_str}_{tier[:1]}", root_midi=note_name_to_midi(note_str), vel_low=vl, vel_high=vh, pcm=pcm, sample_rate=sr))
    write_sf2(out_path, "VCSL Glockenspiel Carillon", "Glockenspiel Bell", zones, release_timecents=1800, decay_timecents=3400)
    print(f"Built {out_path.name} ({len(zones)} zones, {out_path.stat().st_size // 1024} KB)")


def main() -> None:
    root = Path(__file__).resolve().parent.parent.parent
    out_dir = root / "public_domain_pack" / "VCSL_Bells"
    out_dir.mkdir(parents=True, exist_ok=True)
    cache_dir = Path("/tmp/ecarillon_assets/vcsl_cache")

    # Save CC0 license text directly from VCSL repository
    download_cached(VCSL_LICENSE_URL, out_dir / "LICENSE-CC0.txt")

    build_tubular_bells_2(cache_dir, out_dir / "VCSL_Cathedral_Tubular_Bells_2_CC0.sf2")
    build_hand_chimes(cache_dir, out_dir / "VCSL_Choir_Handchimes_CC0.sf2")
    build_glockenspiel(cache_dir, out_dir / "VCSL_Glockenspiel_Carillon_CC0.sf2")


if __name__ == "__main__":
    main()
