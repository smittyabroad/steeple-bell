#!/usr/bin/env python3
"""Split the library into recordings, scores, and bell signals, by season.

Songs are finished audio. Scores are MIDI hymn tunes. Organ preludes and
unfamiliar hymn scores are filed out of the seasonal lists. Bell signals,
soundfonts, and generated carillon patterns are left alone.
"""

from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

SIGNAL_CATEGORIES = {
    "Service Bells",
    "Clock & Hour Tolls",
    "Strike",
    "Quarter Chime",
    "Utility Bells",
    "SoundFonts",
    "Liturgical",
}

# Dense organ chorale preludes. These are not hymn tunes.
PRELUDE_PREFIXES = (
    "mutopia_1000_",
    "mutopia_1006_",
    "mutopia_1009_",
    "mutopia_1010_",
    "mutopia_694_",
    "mutopia_697_",
    "mutopia_701_",
    "mutopia_704_",
    "mutopia_706_",
    "mutopia_713_",
    "mutopia_714_",
    "mutopia_717_",
    "mutopia_723_",
    "mutopia_724_",
    "mutopia_728_",
    "mutopia_753_",
    "mutopia_754_",
    "mutopia_772_",
    "mutopia_884_",
    "mutopia_1616_",
)

# Tune-only titles -> (common hymn name, season)
TUNE_NAMES = {
    "stuttgart (hymntune)": ("Come, Thou Long Expected Jesus", "Advent"),
    "veni emmanuel (hymntune)": ("O Come, O Come Emmanuel", "Advent"),
    "adeste fideles (hymntune)": ("O Come, All Ye Faithful", "Christmas"),
    "antioch (hymntune)": ("Joy to the World", "Christmas"),
    "carol (hymntune)": ("It Came upon the Midnight Clear", "Christmas"),
    "cranham (hymntune)": ("In the Bleak Midwinter", "Christmas"),
    "irby (hymntune)": ("Once in Royal David's City", "Christmas"),
    "mendelssohn (hymntune)": ("Hark the Herald Angels Sing", "Christmas"),
    "regent square (hymntune)": ("Angels from the Realms of Glory", "Christmas"),
    "the first noel (hymntune)": ("The First Noel", "Christmas"),
    "es ist ein' ros (hymntune)": ("Lo, How a Rose E'er Blooming", "Christmas"),
    "greensleeves (hymntune)": ("What Child Is This", "Epiphany"),
    "dix (hymntune)": ("As with Gladness Men of Old", "Epiphany"),
    "wie schoen leuchtet (hymntune)": ("O Morning Star, How Fair and Bright", "Epiphany"),
    "ellacombe (hymntune)": ("The Day of Resurrection", "Easter"),
    "llanfair (hymntune)": ("Christ the Lord Is Risen Today", "Easter"),
    "diademata": ("Crown Him with Many Crowns", "Easter"),
    "toplady": ("Rock of Ages", "Lent"),
    "italian hymn (hymntune)": ("Come, Thou Almighty King", "Pentecost"),
    "azmon (hymntune)": ("O for a Thousand Tongues", "Ordinary Time"),
    "eventide (hymntune)": ("Abide with Me", "Ordinary Time"),
    "ein' feste burg (hymntune)": ("A Mighty Fortress Is Our God", "Ordinary Time"),
    "st. anne (hymntune)": ("O God, Our Help in Ages Past", "Ordinary Time"),
    "old 100th": ("Doxology (Old 100th)", "Ordinary Time"),
    "old 100th (original version)": ("Doxology (Old 100th), original", "Ordinary Time"),
    "blessed assurance (hymntune)": ("Blessed Assurance", "Ordinary Time"),
    "to god be the glory (hymntune)": ("To God Be the Glory", "Ordinary Time"),
    "hyfrydol (hymntune)": ("Love Divine, All Loves Excelling", "Ordinary Time"),
    "hymn to joy (hymntune)": ("Joyful, Joyful, We Adore Thee", "Ordinary Time"),
    "ode to joy": ("Joyful, Joyful, We Adore Thee", "Ordinary Time"),
    "nicea (hymntune)": ("Holy, Holy, Holy", "Pentecost"),
    "nicaea (hymntune)": ("Holy, Holy, Holy", "Pentecost"),
}

# First match wins. Keywords are lowercase substrings.
FAMILIAR = [
    ("Advent", ["o come o come", "o come, o come", "veni emmanuel", "come thou long", "come, thou long", "lo he comes", "lo! he comes", "on jordan", "wake awake", "wachet auf", "creator of the stars", "hark the glad sound", "people look east"]),
    ("Christmas", ["o come all ye", "o come, all ye", "adeste fideles", "hark the herald", "angels we have heard", "joy to the world", "silent night", "stille nacht", "it came upon", "midnight clear", "the first noel", "away in a manger", "god rest ye", "o little town", "while shepherds", "in the bleak", "once in royal", "good christian", "angels from the realms", "angels, from the realms", "lo how a rose", "lo, how a rose"]),
    ("Epiphany", ["we three kings", "what child is this", "as with gladness", "brightest and best", "songs of thankfulness", "o morning star", "wie schoen leuchtet", "wie schön leuchtet"]),
    ("Lent", ["when i survey", "rock of ages", "just as i am", "o sacred head", "near the cross", "old rugged cross", "all glory laud", "hosanna loud", "ah holy jesus", "go to dark gethsemane", "alas and did", "were you there", "jesus keep me near"]),
    ("Easter", ["christ the lord is risen", "jesus christ is risen", "the strife is o", "crown him with many", "all hail the power", "alleluia sing to jesus", "the day of resurrection", "come ye faithful raise"]),
    ("Pentecost", ["holy, holy, holy", "holy holy holy", "come thou almighty", "come, thou almighty", "spirit of god", "breathe on me", "veni creator", "come holy ghost", "come, holy spirit"]),
    ("Ordinary Time", ["amazing grace", "a mighty fortress", "come thou fount", "come, thou fount", "it is well", "this is my father", "blessed assurance", "what a friend", "joyful joyful", "joyful, joyful", "o worship the king", "o for a thousand", "abide with me", "be thou my vision", "how firm a foundation", "i need thee every hour", "to god be the glory", "praise god from whom", "all people that on earth", "love divine", "the church's one foundation", "guide me o thou", "immortal invisible", "now thank we all", "praise to the lord", "faith of our fathers", "onward christian", "onward, christian", "blest be the tie", "jesus loves me", "savior like a shepherd", "softly and tenderly", "leaning on the everlasting", "standing on the promises", "sweet hour", "just a closer walk", "o god our help", "doxology"]),
]


def _season_for_recording(name: str) -> str:
    n = name.lower()
    if "o come, o come" in n or "o come o come" in n:
        return "Advent"
    if "we three kings" in n or "what child is this" in n:
        return "Epiphany"
    if any(k in n for k in ["when i survey", "old rugged", "just as i am", "rock of ages", "near the cross", "at the cross", "at calvary", "jesus paid it all"]):
        return "Lent"
    if any(k in n for k in ["crown him", "all hail the power"]):
        return "Easter"
    if "holy, holy, holy" in n:
        return "Pentecost"
    if any(k in n for k in ["angels we have", "angels, from", "away in a manger", "god rest", "hark the herald", "midnight clear", "joy to the world", "o come, all ye", "o holy night", "o little town", "silent night", "first noel"]):
        return "Christmas"
    return "Ordinary Time"


def _is_prelude(name: str, filename: str) -> bool:
    low = name.lower()
    if filename.startswith(PRELUDE_PREFIXES):
        return True
    return "chorale prelude" in low or low.startswith("chorale setting")


def _familiar_season(name: str) -> str | None:
    n = name.lower()
    mapped = TUNE_NAMES.get(n)
    if mapped:
        return mapped[1]
    for season, keys in FAMILIAR:
        if any(k in n for k in keys):
            return season
    return None


def _classify(kind: str, name: str, filename: str, category: str) -> tuple[str, str | None]:
    """Return (category, replacement name or None)."""
    if kind == "soundfont" or category in SIGNAL_CATEGORIES:
        return category, None
    if filename == "angelus_peal.mid":
        return category, None
    if filename.startswith("carillon_"):
        if "doxology" in name.lower() or "old 100" in name.lower():
            return "Ordinary Time — Scores", None
        if category not in SIGNAL_CATEGORIES:
            return "Service Bells", None
        return category, None
    if kind == "audio" and category in {"Hymns (Full)", "Hymns (Short Chimes)", "Christmas & Epiphany", "Advent"}:
        season = _season_for_recording(name)
        role = "Short songs" if category == "Hymns (Short Chimes)" else "Songs"
        return f"{season} — {role}", None
    if kind != "midi":
        return category, None
    if _is_prelude(name, filename):
        return "Organ preludes — not for the tower", None
    tune = TUNE_NAMES.get(name.lower())
    if tune:
        new_name, season = tune
        return f"{season} — Scores", new_name
    season = _familiar_season(name)
    if season:
        return f"{season} — Scores", None
    return "Other hymns — Scores", None


PLAYLISTS = {
    "Advent — Watch & Wait": [
        "%O Come, O Come Emmanuel%",
        "%Come, Thou Long Expected Jesus%",
        "%Lo He Comes%",
        "%On Jordan%",
    ],
    "Christmas — Carols of the Nativity": [
        "%O Come, All Ye Faithful%",
        "%Hark the Herald%",
        "%Angels We Have Heard%",
        "%Joy to the World%",
        "%Silent Night%",
        "%It Came upon the Midnight Clear%",
        "%The First Noel%",
        "%Away in a Manger%",
        "%O Little Town%",
        "%In the Bleak Midwinter%",
        "%Once in Royal%",
    ],
    "Epiphany — Light of Christ": [
        "%We Three Kings%",
        "%What Child Is This%",
        "%As with Gladness%",
        "%Angels, from the Realms%",
        "%O Morning Star%",
    ],
    "Lent — Penitential & Cross Hymns": [
        "%When I Survey%",
        "%The Old Rugged Cross%",
        "%Jesus Keep Me Near the Cross%",
        "%Rock of Ages%",
        "%Just As I Am%",
        "%O Sacred Head%",
    ],
    "Easter — Resurrection & Praise": [
        "%Crown Him with Many Crowns%",
        "%All Hail the Power%",
        "%Jesus Christ Is Risen Today%",
        "%Christ the Lord Is Risen Today%",
        "%The Day of Resurrection%",
        "%The Strife Is O%",
    ],
    "Pentecost — Come, Holy Spirit": [
        "%Holy, Holy, Holy%",
        "%Come, Thou Almighty King%",
        "%The Spirit of God%",
        "%Doxology (Old 100th)%",
    ],
    "Season after Pentecost — Classic Hymns": [
        "%Amazing Grace%",
        "%A Mighty Fortress%",
        "%Come, Thou Fount%",
        "%It Is Well%",
        "%This Is My Father%",
        "%Blessed Assurance%",
        "%What a Friend%",
        "%Joyful, Joyful%",
        "%Abide with Me%",
    ],
}


def _best_media(conn: sqlite3.Connection, pattern: str) -> int | None:
    row = conn.execute(
        """
        SELECT id FROM media_items
        WHERE name LIKE ? AND kind IN ('audio', 'midi')
          AND category NOT LIKE 'Organ preludes%'
          AND category NOT LIKE '%Short songs'
        ORDER BY
          CASE WHEN category LIKE '%— Songs' THEN 0 WHEN category LIKE '%— Scores' THEN 1 ELSE 2 END,
          CASE WHEN kind = 'audio' THEN 0 ELSE 1 END,
          id
        LIMIT 1
        """,
        (pattern,),
    ).fetchone()
    return int(row["id"]) if row else None


def _refresh_playlists(conn: sqlite3.Connection) -> None:
    for playlist_name, patterns in PLAYLISTS.items():
        row = conn.execute("SELECT id FROM playlists WHERE name = ?", (playlist_name,)).fetchone()
        if row is None:
            print(f"playlist missing: {playlist_name}")
            continue
        pid = int(row["id"])
        conn.execute("DELETE FROM playlist_items WHERE playlist_id = ?", (pid,))
        seen: set[int] = set()
        pos = 0
        for pattern in patterns:
            mid = _best_media(conn, pattern)
            if mid is None or mid in seen:
                continue
            seen.add(mid)
            conn.execute(
                "INSERT INTO playlist_items (playlist_id, media_id, position, gap_sec) VALUES (?, ?, ?, 2.0)",
                (pid, mid, pos),
            )
            pos += 1
        first = conn.execute(
            """
            SELECT m.name FROM playlist_items pi
            JOIN media_items m ON m.id = pi.media_id
            WHERE pi.playlist_id = ? ORDER BY pi.position LIMIT 1
            """,
            (pid,),
        ).fetchone()
        print(f"{playlist_name}: {pos} tracks" + (f", starts with {first['name']}" if first else ""))


def categorize(data_dir: Path) -> None:
    db_path = data_dir / "ecarillon.db"
    conn = sqlite3.connect(db_path, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=15000")
    changed = 0
    with conn:
        rows = list(conn.execute("SELECT id, name, filename, kind, category FROM media_items"))
        for row in rows:
            category, new_name = _classify(row["kind"], row["name"], row["filename"], row["category"])
            if category == row["category"] and new_name is None:
                continue
            if new_name and new_name != row["name"]:
                conn.execute(
                    "UPDATE media_items SET category = ?, name = ? WHERE id = ?",
                    (category, new_name, row["id"]),
                )
            else:
                conn.execute("UPDATE media_items SET category = ? WHERE id = ?", (category, row["id"]))
            changed += 1
        print(f"recategorized {changed} items")
        _refresh_playlists(conn)
    counts = conn.execute(
        "SELECT category, kind, COUNT(*) n FROM media_items GROUP BY category, kind ORDER BY category, kind"
    ).fetchall()
    for row in counts:
        print(f"  {row['n']:4} {row['kind']:10} {row['category']}")
    conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Categorize the tower library by season and sound type.")
    parser.add_argument("--data-dir", required=True, type=Path)
    args = parser.parse_args()
    categorize(args.data_dir)


if __name__ == "__main__":
    main()
