#!/usr/bin/env python3
"""Generate original MIDI arrangements of traditional public-domain carillon peals and clock chimes."""

from __future__ import annotations

import csv
import hashlib
import struct
from pathlib import Path

TICKS_PER_BEAT = 480

# MIDI note numbers
NOTES = {
    "C3": 48, "D3": 50, "E3": 52, "F3": 53, "F#3": 54, "G3": 55, "G#3": 56, "A3": 57, "Bb3": 58, "B3": 59,
    "C4": 60, "C#4": 61, "D4": 62, "Eb4": 63, "E4": 64, "F4": 65, "F#4": 66, "G4": 67, "G#4": 68, "A4": 69, "Bb4": 70, "B4": 71,
    "C5": 72, "C#5": 73, "D5": 74, "Eb5": 75, "E5": 76, "F5": 77, "F#5": 78, "G5": 79, "G#5": 80, "A5": 81, "Bb5": 82, "B5": 83,
    "C6": 84,
}


def _vlq(value: int) -> bytes:
    parts = [value & 0x7F]
    value >>= 7
    while value:
        parts.append((value & 0x7F) | 0x80)
        value >>= 7
    return bytes(reversed(parts))


def write_poly_midi(
    path: Path,
    title: str,
    note_events: list[tuple[float, str | int, float, int]],
    bpm: int = 96,
    program: int = 14,
) -> None:
    """Write a polyphonic SMF (format 0) with (start_sec, pitch, hold_sec, velocity)."""
    us_per_beat = int(60_000_000 / bpm)
    sec_per_tick = (us_per_beat / 1_000_000.0) / TICKS_PER_BEAT

    raw: list[tuple[int, int, bytes]] = [
        (0, 0, b"\xFF\x03" + _vlq(len(title.encode("utf-8"))) + title.encode("utf-8")),
        (0, 1, b"\xFF\x51\x03" + us_per_beat.to_bytes(3, "big")),
        (0, 2, bytes([0xC0, program & 0x7F])),
    ]

    for start_sec, pitch, hold_sec, vel in note_events:
        midi_num = NOTES[pitch] if isinstance(pitch, str) else int(pitch)
        on_t = max(0, int(round(start_sec / sec_per_tick)))
        off_t = max(on_t + 60, int(round((start_sec + hold_sec) / sec_per_tick)))
        raw.append((on_t, 10, bytes([0x90, midi_num & 0x7F, max(1, min(127, vel))])))
        raw.append((off_t, 5, bytes([0x80, midi_num & 0x7F, 0])))

    raw.sort(key=lambda x: (x[0], x[1]))
    trk = bytearray()
    last = 0
    for tick, _order, payload in raw:
        delta = max(0, tick - last)
        last = tick
        trk.extend(_vlq(delta))
        trk.extend(payload)
    trk.extend(b"\x00\xFF\x2F\x00")

    header = b"MThd" + struct.pack(">IHHH", 6, 0, 1, TICKS_PER_BEAT)
    track = b"MTrk" + struct.pack(">I", len(trk)) + bytes(trk)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(header + track)


def build_quarter_phrases(
    phrases: list[list[str]],
    note_step: float = 0.65,
    phrase_gap: float = 0.95,
    hold_sec: float = 2.6,
    vel: int = 96,
) -> list[tuple[float, str, float, int]]:
    events: list[tuple[float, str, float, int]] = []
    t = 0.0
    for p_idx, phrase in enumerate(phrases):
        for i, note in enumerate(phrase):
            is_last = (p_idx == len(phrases) - 1) and (i == len(phrase) - 1)
            events.append((t, note, hold_sec * (1.45 if is_last else 1.0), vel + (6 if is_last else 0)))
            t += note_step
        t += phrase_gap
    return events


def generate_collection(out_dir: Path) -> list[dict[str, str]]:
    out_dir.mkdir(parents=True, exist_ok=True)
    specs: list[tuple[str, str, str, list[tuple[float, str | int, float, int]], int]] = []

    # 1. Westminster Quarters (Cambridge 1793, in E major: G#4, F#4, E4, B3)
    w1 = ["G#4", "F#4", "E4", "B3"]
    w2 = ["E4", "G#4", "F#4", "B3"]
    w3 = ["E4", "F#4", "G#4", "E4"]
    w4 = ["G#4", "E4", "F#4", "B3"]
    w5 = ["B3", "F#4", "G#4", "E4"]
    for q_idx, ph in enumerate(([w1], [w2, w3], [w4, w5, w1], [w2, w3, w4, w5]), start=1):
        specs.append((
            f"westminster_chime_q{q_idx}.mid",
            f"Westminster Chime Q{q_idx}",
            "Quarter Chime",
            build_quarter_phrases(ph, note_step=0.68, phrase_gap=0.9, hold_sec=2.8, vel=96),
            90,
        ))

    # 2. Whittington Chimes (Bow Bells, London - 8-bell C major scale permutations)
    wh1 = ["C5", "B4", "A4", "G4", "F4", "E4", "D4", "C4"]
    wh2 = ["C4", "E4", "G4", "C5", "B4", "G4", "E4", "C4"]
    wh3 = ["C5", "A4", "F4", "D4", "B4", "G4", "E4", "C4"]
    wh4 = ["C4", "D4", "E4", "F4", "G4", "A4", "B4", "C5"]
    for q_idx, ph in enumerate(([wh1], [wh1, wh2], [wh1, wh2, wh3], [wh1, wh2, wh3, wh4]), start=1):
        specs.append((
            f"whittington_chime_q{q_idx}.mid",
            f"Whittington Chime Q{q_idx}",
            "Quarter Chime",
            build_quarter_phrases(ph, note_step=0.45, phrase_gap=0.85, hold_sec=2.4, vel=94),
            96,
        ))

    # 3. St. Michael's Chimes (Charleston, SC - 8-bell classic quarters)
    sm1 = ["C5", "G4", "A4", "E4", "F4", "D4", "G4", "C4"]
    sm2 = ["E4", "G4", "C5", "B4", "A4", "G4", "F4", "E4"]
    sm3 = ["D4", "F4", "A4", "G4", "E4", "C4", "D4", "C4"]
    sm4 = ["C4", "E4", "G4", "C5", "A4", "F4", "G4", "C4"]
    for q_idx, ph in enumerate(([sm1], [sm1, sm2], [sm1, sm2, sm3], [sm1, sm2, sm3, sm4]), start=1):
        specs.append((
            f"st_michaels_chime_q{q_idx}.mid",
            f"St. Michael's Chime Q{q_idx}",
            "Quarter Chime",
            build_quarter_phrases(ph, note_step=0.50, phrase_gap=0.85, hold_sec=2.5, vel=94),
            96,
        ))

    # 4. Canterbury Cathedral Chimes (4-bell contemplative quarters in F major)
    ca1 = ["A4", "G4", "F4", "C4"]
    ca2 = ["F4", "A4", "G4", "C4"]
    ca3 = ["C4", "F4", "A4", "G4"]
    ca4 = ["G4", "F4", "A4", "F4"]
    for q_idx, ph in enumerate(([ca1], [ca1, ca2], [ca1, ca2, ca3], [ca1, ca2, ca3, ca4]), start=1):
        specs.append((
            f"canterbury_chime_q{q_idx}.mid",
            f"Canterbury Chime Q{q_idx}",
            "Quarter Chime",
            build_quarter_phrases(ph, note_step=0.72, phrase_gap=0.95, hold_sec=2.9, vel=92),
            88,
        ))

    # 5. Winchester Chimes (English 6-bell quarters in G major)
    wi1 = ["D5", "B4", "G4", "A4", "F#4", "G4"]
    wi2 = ["G4", "A4", "B4", "D5", "C5", "B4"]
    wi3 = ["B4", "D5", "C5", "A4", "F#4", "G4"]
    wi4 = ["D5", "C5", "B4", "A4", "G4", "D4"]
    for q_idx, ph in enumerate(([wi1], [wi1, wi2], [wi1, wi2, wi3], [wi1, wi2, wi3, wi4]), start=1):
        specs.append((
            f"winchester_chime_q{q_idx}.mid",
            f"Winchester Chime Q{q_idx}",
            "Quarter Chime",
            build_quarter_phrases(ph, note_step=0.56, phrase_gap=0.90, hold_sec=2.6, vel=94),
            92,
        ))

    # 6. Traditional Angelus Peal (3 + 3 + 3 + 9)
    ang: list[tuple[float, str | int, float, int]] = []
    t = 0.0
    for _g in range(3):
        for k in range(3):
            ang.append((t, "E4", 3.4, 96 if k < 2 else 104))
            t += 1.25
        t += 1.75
    for i in range(9):
        ang.append((t, "E4" if i % 2 == 0 else "G#4", 3.2 if i < 8 else 4.8, 102 if i < 8 else 112))
        if i == 8:
            ang.append((t, "B3", 4.8, 92))
        t += 0.85
    specs.append(("angelus_peal_traditional.mid", "Angelus Peal (Traditional 3-3-3-9)", "Service Bells", ang, 92))

    # 7. Call to Worship Change-Ringing Rounds & Queens (8-bell C major)
    rounds = ["C5", "B4", "A4", "G4", "F4", "E4", "D4", "C4"]
    queens = ["C5", "A4", "F4", "D4", "B4", "G4", "E4", "C4"]
    tittums = ["C5", "F4", "B4", "E4", "A4", "D4", "G4", "C4"]
    cw: list[tuple[float, str | int, float, int]] = []
    t = 0.0
    for seq in (rounds, rounds, queens, queens, tittums, rounds):
        for n in seq:
            cw.append((t, n, 2.2, 98))
            t += 0.36
        t += 0.25
    cw.append((t, "C4", 4.5, 110))
    cw.append((t, "G4", 4.5, 96))
    cw.append((t, "C5", 4.5, 102))
    specs.append(("call_to_worship_rounds_peal.mid", "Call to Worship Change-Ringing Peal", "Service Bells", cw, 104))

    # 8. Festive Easter / Christmas Peal (Joyful full-tower peal in C & G)
    fest: list[tuple[float, str | int, float, int]] = []
    t = 0.0
    for phrase in (
        [("C4", "E4"), ("G4", "C5"), ("E4", "G4"), ("C5", "E5")],
        [("D4", "G4"), ("B4", "D5"), ("C5", "E5"), ("G4", "B4")],
        [("C4", "C5"), ("D4", "D5"), ("E4", "E5"), ("G4", "G5")],
    ):
        for lo, hi in phrase:
            fest.append((t, lo, 2.6, 98))
            fest.append((t + 0.03, hi, 2.6, 106))
            t += 0.55
        t += 0.35
    # Descending cascade + grand chord
    for n in ["C6", "B5", "A5", "G5", "F5", "E5", "D5", "C5", "G4", "E4", "C4"]:
        fest.append((t, n, 2.8, 104))
        t += 0.28
    for chord_n, v in (("C3", 104), ("G3", 98), ("C4", 104), ("E4", 100), ("G4", 102), ("C5", 112)):
        fest.append((t, chord_n, 5.2, v))
    specs.append(("festive_easter_christmas_peal.mid", "Festive Peal (Easter & Christmas)", "Easter", fest, 108))

    # 9. Wedding Joyful Peal
    wed: list[tuple[float, str | int, float, int]] = []
    t = 0.0
    motifs = [
        ["C4", "E4", "G4", "C5", "G4", "E4"],
        ["D4", "F4", "A4", "D5", "A4", "F4"],
        ["E4", "G4", "B4", "E5", "B4", "G4"],
        ["C4", "G4", "C5", "E5", "G5", "C6"],
    ]
    for m in motifs:
        for idx, n in enumerate(m):
            wed.append((t, n, 2.4, 96 + idx * 3))
            t += 0.32
        t += 0.25
    for _rep in range(2):
        for n in ["C5", "G4", "E4", "G4", "C5", "E5", "G5", "C5"]:
            wed.append((t, n, 2.2, 102))
            t += 0.30
    for chord_n in ("C4", "E4", "G4", "C5"):
        wed.append((t, chord_n, 4.8, 108))
    specs.append(("wedding_joyful_peal.mid", "Wedding Joyful Peal", "Service Bells", wed, 110))

    # 10. Lenten Penitential Toll (slow minor-third toll in D minor)
    lent: list[tuple[float, str | int, float, int]] = []
    t = 0.0
    for i in range(6):
        lent.append((t, "D4", 4.2, 82))
        t += 2.2
        lent.append((t, "F4", 4.2, 76))
        t += 2.2
        lent.append((t, "A3", 4.8, 86))
        t += 2.8
    lent.append((t, "D3", 5.5, 88))
    specs.append(("lenten_penitential_toll.mid", "Lenten Penitential Bell Toll", "Lent", lent, 72))

    # 11. Solemn Funeral Passing Bell (deep slow bourdon G3/D3 toll)
    fun: list[tuple[float, str | int, float, int]] = []
    t = 0.0
    for i in range(9):
        fun.append((t, "G3" if i % 3 != 2 else "D3", 5.2, 88))
        t += 3.5
    specs.append(("solemn_funeral_passing_bell.mid", "Solemn Passing Bell (9 Tolls)", "Service Bells", fun, 66))

    # 12. Vespers Evening Curfew Bell (peaceful 8-bell evening peal)
    vesp: list[tuple[float, str | int, float, int]] = []
    t = 0.0
    for seq in (
        ["G4", "E4", "C4", "D4", "E4", "G4"],
        ["A4", "G4", "E4", "D4", "C4"],
        ["G4", "F4", "E4", "D4", "C4"],
    ):
        for n in seq:
            vesp.append((t, n, 3.2, 86))
            t += 0.72
        t += 0.9
    vesp.append((t, "C4", 5.0, 90))
    vesp.append((t + 0.05, "G4", 5.0, 82))
    specs.append(("vespers_evening_curfew_bell.mid", "Vespers Evening Curfew Chime", "Service Bells", vesp, 80))

    # 13. Doxology (Old 100th) Carillon Fanfare (Genevan Psalter 1551, PD)
    old100_melody = [
        ("G4", 0.9), ("G4", 0.6), ("F#4", 0.6), ("E4", 0.6), ("D4", 0.6), ("G4", 0.9), ("A4", 0.9), ("B4", 1.3),
        ("B4", 0.9), ("B4", 0.6), ("B4", 0.6), ("A4", 0.6), ("G4", 0.6), ("C5", 0.9), ("B4", 0.9), ("A4", 1.3),
        ("G4", 0.9), ("A4", 0.6), ("B4", 0.6), ("A4", 0.6), ("G4", 0.6), ("E4", 0.9), ("F#4", 0.9), ("G4", 1.3),
        ("D5", 0.9), ("B4", 0.6), ("G4", 0.6), ("A4", 0.6), ("C5", 0.6), ("B4", 0.9), ("A4", 0.9), ("G4", 2.2),
    ]
    dox: list[tuple[float, str | int, float, int]] = []
    t = 0.0
    for idx, (n, dur) in enumerate(old100_melody):
        dox.append((t, n, max(2.2, dur * 1.6), 102))
        if idx in (0, 7, 15, 23, 31):
            # Add gentle octave/fifth bass bell support at phrase anchors
            bass = {"G4": "G3", "B4": "G3", "A4": "D4"}[n]
            dox.append((t, bass, 3.2, 86))
        t += dur
    specs.append(("doxology_old_100th_fanfare.mid", "Doxology (Old 100th) Carillon", "Ordinary Time", dox, 96))

    catalog_rows: list[dict[str, str]] = []
    for fname, title, category, evs, bpm in specs:
        fpath = out_dir / fname
        write_poly_midi(fpath, title, evs, bpm=bpm, program=14)
        sha = hashlib.sha256(fpath.read_bytes()).hexdigest()
        catalog_rows.append({
            "filename": fname,
            "title": title,
            "category": category,
            "license": "Original arrangement of Public Domain melody (CC0 / Steeple Bell Co.)",
            "sha256": sha,
        })

    with (out_dir / "CARILLON-CATALOG.csv").open("w", newline="", encoding="utf-8") as cf:
        writer = csv.DictWriter(cf, fieldnames=["filename", "title", "category", "license", "sha256"])
        writer.writeheader()
        writer.writerows(catalog_rows)

    print(f"Generated {len(catalog_rows)} carillon MIDI files in {out_dir}")
    return catalog_rows


def main() -> None:
    root = Path(__file__).resolve().parent.parent.parent
    generate_collection(root / "public_domain_pack" / "Carillon_Peals_and_Chimes")


if __name__ == "__main__":
    main()
