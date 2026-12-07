#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import re
import sqlite3
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.audio.synth import parse_midi_notes  # noqa: E402

KNOWN_SOUNDFONT_NAMES: dict[str, str] = {
    "FreePats_TubularBells_20241130.sf2": "Tubular Bells (FreePats Full, CC0)",
    "FreePats_TubularBells_small_20241130.sf2": "Tubular Bells (FreePats, CC0)",
    "VCSL_Cathedral_Tubular_Bells_2_CC0.sf2": "Cathedral Tubular Bells II (VCSL, CC0)",
    "VCSL_Choir_Handchimes_CC0.sf2": "Choir Handchimes (VCSL, CC0)",
    "VCSL_Glockenspiel_Carillon_CC0.sf2": "Glockenspiel Carillon (VCSL, CC0)",
    "FreePats_ChurchOrgan_20190924.sf2": "Church Pipe Organ (FreePats, CC0)",
}

LEGACY_SOUNDFONT_FILENAMES = {
    "Tubular_Bells_CCBY3.sf2",
    "FreePats_TubularBells_small_20241130.sf2",
}


def clean_hymn_title(stem: str) -> str:
    # Strip Open Hymnal numeric prefix like "047."
    s = re.sub(r"^\d+\.", "", stem)
    # Split off tune name suffix after first hyphen when present
    if "-" in s:
        title_part, _tune = s.split("-", 1)
    else:
        title_part = s
    title = title_part.replace("_", " ").strip()
    return title or stem


def classify_hymn(stem: str, title: str) -> str:
    # Open Hymnal number ranges align directly with liturgical seasons
    m = re.match(r"^(\d+)\.", stem)
    num = int(m.group(1)) if m else 0
    if num:
        if 36 <= num <= 52:
            return "Advent"
        if 53 <= num <= 84:
            return "Christmas"
        if 85 <= num <= 96:
            return "Epiphany"
        if 97 <= num <= 123:
            return "Lent"
        if 124 <= num <= 138:
            return "Easter"
        if 139 <= num <= 150:
            return "Pentecost"
        return "Ordinary Time"

    low = title.lower()
    if any(k in low for k in ("advent", "emmanuel", "long expected jesus", "stars of night", "jordans bank", "jordan's bank", "wachet auf", "nun komm")):
        return "Advent"
    if any(k in low for k in ("christmas", "nativity", "bethlehem", "silent night", "manger", "noel", "noël", "herald angels", "first noel", "joy to the world", "come all ye faithful", "minuit", "in dulci jubilo", "vom himmel hoch")):
        return "Christmas"
    if any(k in low for k in ("epiphany", "three kings", "brightest and best", "as with gladness")):
        return "Epiphany"
    if any(k in low for k in ("calvary", "cross", "crucif", "gethsemane", "passion", "lent", "forty days", "sacred head", "there is a fountain", "man of sorrows", "penitential", "o haupt", "herzliebster")):
        return "Lent"
    if any(k in low for k in ("risen", "easter", "resurrection", "crown him", "christ the lord is risen", "strife is oer", "strife is o'er", "thine be the glory", "eastertide", "christ lag")):
        return "Easter"
    if any(k in low for k in ("pentecost", "holy spirit", "holy ghost", "comforter", "veni creator", "komm, gott schöpfer")):
        return "Pentecost"
    return "Ordinary Time"


def _load_dir_catalog(source_dir: Path) -> dict[str, dict[str, str]]:
    """Load CARILLON-CATALOG.csv or MUTOPIA-CATALOG.csv if present in source_dir."""
    catalog: dict[str, dict[str, str]] = {}
    for cname in ("CARILLON-CATALOG.csv", "MUTOPIA-CATALOG.csv"):
        cpath = source_dir / cname
        if cpath.is_file():
            with cpath.open("r", encoding="utf-8") as f:
                for row in csv.DictReader(f):
                    fname = row.get("filename", "").strip()
                    if fname:
                        catalog[fname] = row
    return catalog


def cleanup_legacy_assets(
    conn: sqlite3.Connection,
    media_dir: Path,
    cleared_zip: Path | None = None,
) -> tuple[int, int]:
    """Remove legacy CC-BY SoundFont and uncleared Open Hymnal pd_*.mid items, preserving customer audio."""
    removed_sf = 0
    removed_midi = 0

    for sf_name in LEGACY_SOUNDFONT_FILENAMES:
        rows = conn.execute(
            "SELECT id, filename FROM media_items WHERE kind = 'soundfont' AND filename = ?",
            (sf_name,),
        ).fetchall()
        for r in rows:
            conn.execute("DELETE FROM media_items WHERE id = ?", (r["id"],))
            (media_dir / r["filename"]).unlink(missing_ok=True)
            removed_sf += 1

    if cleared_zip and cleared_zip.is_file():
        allowed_pd_filenames: set[str] = set()
        with zipfile.ZipFile(cleared_zip, "r") as zf:
            for info in zf.infolist():
                if not info.is_dir() and Path(info.filename).suffix.lower() in (".mid", ".midi"):
                    stem = Path(info.filename).stem
                    allowed_pd_filenames.add(f"pd_{re.sub(r'[^a-zA-Z0-9_-]+', '_', stem).strip('_')}.mid")

        rows = conn.execute(
            "SELECT id, filename FROM media_items WHERE kind = 'midi' AND is_builtin = 0 AND filename LIKE 'pd_%'"
        ).fetchall()
        for r in rows:
            if r["filename"] not in allowed_pd_filenames:
                conn.execute("DELETE FROM media_items WHERE id = ?", (r["id"],))
                (media_dir / r["filename"]).unlink(missing_ok=True)
                removed_midi += 1

    return removed_sf, removed_midi


def import_assets(
    data_dir: Path,
    source_path: Path | None = None,
    soundfont_path: Path | None = None,
    soundfont_paths: list[Path] | None = None,
    set_default_soundfont: str | None = None,
    category_override: str | None = None,
    cleanup_legacy: bool = False,
    cleared_zip: Path | None = None,
) -> tuple[int, int]:
    db_path = data_dir / "ecarillon.db"
    media_dir = data_dir / "media"
    media_dir.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    now = datetime.now(timezone.utc).isoformat()

    if cleanup_legacy:
        cz = cleared_zip or (source_path if source_path and source_path.suffix.lower() == ".zip" else None)
        rm_sf, rm_mid = cleanup_legacy_assets(conn, media_dir, cz)
        print(f"Legacy cleanup: {rm_sf} old SoundFont(s), {rm_mid} uncleared Open Hymnal MIDI(s) removed.")

    existing_filenames = {
        r["filename"] for r in conn.execute("SELECT filename FROM media_items").fetchall()
    }
    existing_midi_names = {
        r["name"].lower() for r in conn.execute("SELECT name FROM media_items WHERE kind = 'midi'").fetchall()
    }

    imported = 0
    skipped = 0

    all_sfs: list[Path] = []
    if soundfont_path:
        all_sfs.append(soundfont_path)
    if soundfont_paths:
        all_sfs.extend(soundfont_paths)

    for sf in all_sfs:
        if not sf.is_file():
            continue
        sf_name = sf.name
        display_name = KNOWN_SOUNDFONT_NAMES.get(sf_name, sf.stem.replace("_", " "))
        if sf_name not in existing_filenames:
            dst_sf = media_dir / sf_name
            dst_sf.write_bytes(sf.read_bytes())
            cur = conn.execute(
                """
                INSERT INTO media_items (name, filename, kind, category, duration_sec, is_builtin, created_at)
                VALUES (?, ?, 'soundfont', 'SoundFonts', 0.0, 0, ?)
                """,
                (display_name, sf_name, now),
            )
            sf_id = cur.lastrowid
            row = conn.execute("SELECT value FROM settings WHERE key = 'default_soundfont_id'").fetchone()
            existing_sf = None
            if row and row["value"].isdigit():
                existing_sf = conn.execute("SELECT id FROM media_items WHERE id = ?", (int(row["value"]),)).fetchone()
            if sf_id and not existing_sf:
                conn.execute(
                    "INSERT INTO settings (key, value) VALUES ('default_soundfont_id', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (str(sf_id),),
                )
            existing_filenames.add(sf_name)
            print(f"Imported SoundFont: {sf_name} -> '{display_name}'")

    if set_default_soundfont:
        row = conn.execute(
            "SELECT id, name, filename FROM media_items WHERE kind = 'soundfont' AND (filename = ? OR name LIKE ?)",
            (set_default_soundfont, f"%{set_default_soundfont}%"),
        ).fetchone()
        if row:
            conn.execute(
                "INSERT INTO settings (key, value) VALUES ('default_soundfont_id', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (str(row["id"]),),
            )
            print(f"Set default_soundfont_id = {row['id']} ({row['name']})")

    def _add_midi(orig_name: str, raw_bytes: bytes, cat_meta: dict[str, str] | None = None, prefix: str = "pd") -> None:
        nonlocal imported, skipped
        stem = Path(orig_name).stem
        if cat_meta and cat_meta.get("title"):
            title = cat_meta["title"].strip()
        else:
            title = clean_hymn_title(stem)

        safe_name = f"{prefix}_{re.sub(r'[^a-zA-Z0-9_-]+', '_', stem).strip('_')}.mid"
        if safe_name in existing_filenames:
            skipped += 1
            return

        if title.lower() in existing_midi_names:
            composer = (cat_meta or {}).get("composer", "").strip()
            if composer:
                short_comp = composer.split("(")[0].strip()
                candidate = f"{title} ({short_comp})"
                if candidate.lower() in existing_midi_names:
                    skipped += 1
                    return
                title = candidate
            else:
                skipped += 1
                return

        dst = media_dir / safe_name
        dst.write_bytes(raw_bytes)
        try:
            _, dur = parse_midi_notes(dst)
        except Exception:
            dur = 0.0

        if category_override:
            cat = category_override
        elif cat_meta and (cat_meta.get("category") or cat_meta.get("season")):
            cat = (cat_meta.get("category") or cat_meta.get("season") or "Ordinary Time").strip()
        else:
            cat = classify_hymn(stem, title)

        conn.execute(
            """
            INSERT INTO media_items (name, filename, kind, category, duration_sec, is_builtin, created_at)
            VALUES (?, ?, 'midi', ?, ?, 0, ?)
            """,
            (title, safe_name, cat, dur, now),
        )
        existing_filenames.add(safe_name)
        existing_midi_names.add(title.lower())
        imported += 1

    if source_path is not None:
        if source_path.is_file() and source_path.suffix.lower() == ".zip":
            with zipfile.ZipFile(source_path, "r") as zf:
                for info in sorted(zf.infolist(), key=lambda x: x.filename):
                    if info.is_dir():
                        continue
                    if Path(info.filename).suffix.lower() in (".mid", ".midi"):
                        _add_midi(Path(info.filename).name, zf.read(info), prefix="pd")
        elif source_path.is_dir():
            catalog = _load_dir_catalog(source_path)
            for p in sorted(source_path.rglob("*")):
                if p.is_file() and p.suffix.lower() in (".mid", ".midi"):
                    meta = catalog.get(p.name)
                    prefix = "carillon" if "Carillon" in source_path.name else ("mutopia" if p.name.startswith("mutopia_") else "pd")
                    raw_stem = p.name.removeprefix("mutopia_") if prefix == "mutopia" else p.name
                    _add_midi(raw_stem, p.read_bytes(), cat_meta=meta, prefix=prefix)
        else:
            raise FileNotFoundError(f"Unsupported source path: {source_path}")

    conn.commit()
    conn.close()
    return imported, skipped


def main() -> None:
    parser = argparse.ArgumentParser(description="Import public domain MIDI hymns and SoundFonts into Steeple Bell.")
    parser.add_argument("--data-dir", required=True, type=Path, help="Path to eCarillon/Steeple Bell data directory")
    parser.add_argument("--source", action="append", default=[], type=Path, help="Path to MIDI zip archive or directory (repeatable)")
    parser.add_argument("--soundfont", action="append", default=[], type=Path, help="Path to .sf2 SoundFont to import (repeatable)")
    parser.add_argument("--set-default-soundfont", default=None, help="Filename or name substring of SoundFont to set as default")
    parser.add_argument("--category-override", default=None, help="Optional category override for imported MIDI sources")
    parser.add_argument("--cleanup-legacy", action="store_true", help="Remove legacy CC-BY SoundFont and uncleared Open Hymnal MIDIs")
    parser.add_argument("--cleared-zip", type=Path, default=None, help="Cleared Open Hymnal zip used to validate pd_*.mid during cleanup")
    args = parser.parse_args()

    sources: list[Path | None] = list(args.source) if args.source else [None]
    total_imported = 0
    total_skipped = 0
    for idx, src in enumerate(sources):
        imp, skp = import_assets(
            data_dir=args.data_dir,
            source_path=src,
            soundfont_paths=args.soundfont if idx == 0 else None,
            set_default_soundfont=args.set_default_soundfont if idx == len(sources) - 1 else None,
            category_override=args.category_override,
            cleanup_legacy=(args.cleanup_legacy and idx == 0),
            cleared_zip=args.cleared_zip,
        )
        total_imported += imp
        total_skipped += skp
    print(f"Import complete: {total_imported} imported, {total_skipped} skipped (already present).")


if __name__ == "__main__":
    main()
