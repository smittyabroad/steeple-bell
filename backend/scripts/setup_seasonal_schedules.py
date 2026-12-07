#!/usr/bin/env python3
"""Curate 7 liturgical seasonal playlists (pinned bell opener + shuffled music) and seasonal schedules."""

from __future__ import annotations

import argparse
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


def _find_media(conn: sqlite3.Connection, patterns: list[str], kind: str | None = None) -> int | None:
    for pat in patterns:
        sql = "SELECT id FROM media_items WHERE LOWER(name) LIKE LOWER(?)"
        args: list[str] = [pat]
        if kind:
            sql += " AND kind = ?"
            args.append(kind)
        sql += " ORDER BY CASE WHEN kind = 'audio' THEN 0 ELSE 1 END, id ASC LIMIT 1"
        row = conn.execute(sql, args).fetchone()
        if row:
            return int(row["id"])
    return None


def _upsert_playlist(
    conn: sqlite3.Connection,
    name: str,
    description: str,
    play_mode: str,
    play_count: int,
    lead_in_media_id: int | None,
    lead_in_gap_sec: float,
    items: list[tuple[int, float]],
    now: str,
) -> int:
    row = conn.execute("SELECT id FROM playlists WHERE name = ?", (name,)).fetchone()
    if row:
        pid = int(row["id"])
        conn.execute(
            """
            UPDATE playlists
            SET description = ?, play_mode = ?, play_count = ?, lead_in_media_id = ?, lead_in_gap_sec = ?, rotation_index = 0
            WHERE id = ?
            """,
            (description, play_mode, play_count, lead_in_media_id, lead_in_gap_sec, pid),
        )
        conn.execute("DELETE FROM playlist_items WHERE playlist_id = ?", (pid,))
    else:
        cur = conn.execute(
            """
            INSERT INTO playlists (name, description, play_mode, play_count, lead_in_media_id, lead_in_gap_sec, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (name, description, play_mode, play_count, lead_in_media_id, lead_in_gap_sec, now),
        )
        assert cur.lastrowid is not None
        pid = int(cur.lastrowid)

    seen: set[int] = set()
    pos = 0
    for mid, gap in items:
        if mid in seen:
            continue
        seen.add(mid)
        conn.execute(
            "INSERT INTO playlist_items (playlist_id, media_id, position, gap_sec) VALUES (?, ?, ?, ?)",
            (pid, mid, pos, gap),
        )
        pos += 1
    return pid


def _upsert_consolidated_schedule(
    conn: sqlite3.Connection,
    name: str,
    days_of_week: str,
    time_hhmm: str,
    fallback_target_type: str,
    fallback_target_id: int,
    default_volume: int,
    priority: int,
    season_targets: list[tuple[str, str, int, int]],
    now: str,
) -> int:
    row = conn.execute("SELECT id FROM schedules WHERE name = ?", (name,)).fetchone()
    if row:
        sched_id = int(row["id"])
        conn.execute(
            """
            UPDATE schedules
            SET enabled = 1, days_of_week = ?, time_hhmm = ?, target_type = ?,
                target_id = ?, profile_slug = 'all', volume = ?, priority = ?
            WHERE id = ?
            """,
            (days_of_week, time_hhmm, fallback_target_type, fallback_target_id, default_volume, priority, sched_id),
        )
    else:
        cur = conn.execute(
            """
            INSERT INTO schedules (name, enabled, days_of_week, time_hhmm, target_type, target_id, profile_slug, volume, priority, created_at)
            VALUES (?, 1, ?, ?, ?, ?, 'all', ?, ?, ?)
            """,
            (name, days_of_week, time_hhmm, fallback_target_type, fallback_target_id, default_volume, priority, now),
        )
        assert cur.lastrowid is not None
        sched_id = int(cur.lastrowid)

    conn.execute("DELETE FROM schedule_season_targets WHERE schedule_id = ?", (sched_id,))
    for slug, ttype, tid, vol in season_targets:
        conn.execute(
            """
            INSERT INTO schedule_season_targets (schedule_id, profile_slug, target_type, target_id, volume)
            VALUES (?, ?, ?, ?, ?)
            """,
            (sched_id, slug, ttype, tid, vol),
        )
    return sched_id


def setup_seasonal(data_dir: Path) -> None:
    db_path = data_dir / "ecarillon.db"
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    now = datetime.now(timezone.utc).isoformat()

    def pick(candidates: list[list[str]], default_gap: float = 2.0) -> list[tuple[int, float]]:
        out: list[tuple[int, float]] = []
        for pats in candidates:
            mid = _find_media(conn, pats)
            if mid is not None:
                out.append((mid, default_gap))
        return out

    noon_toll_id = _find_media(conn, ["12toll", "%12toll%"])
    angelus_333_id = _find_media(conn, ["Angelus 3+3+3 Toll", "%Angelus 3+3+3 Toll%"])
    call_peal_id = _find_media(conn, ["%Call to Worship Change-Ringing Peal%"])
    festive_peal_id = _find_media(conn, ["%Festive Peal (Easter & Christmas)%"]) or call_peal_id
    lenten_toll_id = _find_media(conn, ["%Lenten Penitential Bell Toll%"]) or call_peal_id
    if noon_toll_id is None or angelus_333_id is None or call_peal_id is None:
        raise RuntimeError(
            f"Missing required bell media: noon_toll_id={noon_toll_id}, angelus_333_id={angelus_333_id}, call_peal_id={call_peal_id}"
        )

    # Each season pins 12toll as lead_in_media_id (always plays first at Noon)
    # and keeps playlist_items strictly as seasonal hymns with play_mode='shuffle_one', play_count=2.
    seasonal_defs = [
        (
            "advent",
            "Advent",
            "Advent — Watch & Wait",
            "Noon toll (12toll) followed by 2 shuffled Advent hymns",
            75,
            [
                ["%O Come, O Come Emmanuel%"],
                ["%It Came upon the Midnight Clear%"],
                ["%Come, Thou Long%Expected Jesus%", "%Stuttgart%"],
                ["%Lo! He Comes%Clouds Descending%", "%Lo He Comes%"],
                ["%On Jordan%Baptist%"],
                ["%Creator of the Stars of Night%"],
            ],
        ),
        (
            "christmas",
            "Christmas",
            "Christmas — Carols of the Nativity",
            "Noon toll (12toll) followed by 2 shuffled Christmas carols",
            85,
            [
                ["%O Come, All Ye Faithful%", "%Adeste Fideles%"],
                ["%Hark the Herald Angels Sing%", "%Mendelssohn%"],
                ["%Angels We Have Heard on High%"],
                ["%Joy to the World%", "%Antioch%"],
                ["%Silent Night%"],
                ["%In the Bleak Midwinter%"],
                ["%Once in Royal%"],
            ],
        ),
        (
            "epiphany",
            "Epiphany",
            "Epiphany — Light of Christ",
            "Noon toll (12toll) followed by 2 shuffled Epiphany hymns",
            80,
            [
                ["%We Three Kings%"],
                ["%Angels, from the Realms of Glory%", "%Regent Square%"],
                ["%What Child Is This%", "%Greensleeves%"],
                ["%Brightest and Best%"],
                ["%As With Gladness%", "%Dix (%"],
                ["%Wie schoen leuchtet%", "%Wie Schon Leuchtet%", "%O Morning Star%"],
            ],
        ),
        (
            "lent",
            "Lent",
            "Lent — Penitential & Cross Hymns",
            "Noon toll (12toll) followed by 2 shuffled Lenten hymns",
            70,
            [
                ["%When I Survey the Wondrous Cross%"],
                ["%The Old Rugged Cross%"],
                ["%Jesus Keep Me Near the Cross%", "%Near the Cross%"],
                ["%Rock of Ages%"],
                ["%Just As I Am%"],
                ["%O Sacred Head%", "%O Haupt voll Blut%"],
            ],
        ),
        (
            "easter",
            "Easter",
            "Easter — Resurrection & Praise",
            "Noon toll (12toll) followed by 2 shuffled Easter hymns",
            85,
            [
                ["%Crown Him with Many Crowns%", "%Diademata%"],
                ["%All Hail the Power of Jesus%Name%"],
                ["%Joyful, Joyful, We Adore Thee%"],
                ["%Christ the Lord Is Risen Today%", "%Jesus Christ Is Risen Today%", "%Llanfair%"],
                ["%The Day of Resurrection%", "%Ellacombe%"],
                ["%The Strife Is O%"],
            ],
        ),
        (
            "pentecost",
            "Pentecost",
            "Pentecost — Come, Holy Spirit",
            "Noon toll (12toll) followed by 2 shuffled Pentecost hymns",
            85,
            [
                ["%Holy, Holy, Holy%", "%Nicaea%"],
                ["%Come, Holy Spirit%", "%Veni Creator%"],
                ["%Come, Thou Almighty King%", "%Italian Hymn%"],
                ["%The Spirit of God%"],
                ["%Komm, Gott%", "%Komm, Heiliger Geist%"],
                ["%Doxology (Old 100th) Carillon%"],
            ],
        ),
        (
            "ordinary",
            "Ordinary Time",
            "Season after Pentecost — Classic Hymns",
            "Noon toll (12toll) followed by 2 shuffled classic hymns",
            80,
            [
                ["%A Mighty Fortress Is Our God%", "%Ein' Feste Burg%"],
                ["%Amazing Grace! How Sweet the Sound%", "%New Britain%"],
                ["%Come, Thou Fount of Every Blessing%", "%Nettleton%"],
                ["%It Is Well with My Soul%", "%Ville de Havre%"],
                ["%This Is My Father's World%", "%Terra Beata%"],
                ["%Doxology (Old 100th) Carillon%"],
            ],
        ),
    ]

    playlist_ids: dict[str, tuple[str, str, int, int]] = {}
    for slug, label, pname, pdesc, vol, candidates in seasonal_defs:
        tracks = pick(candidates, default_gap=2.0)
        pid = _upsert_playlist(
            conn,
            name=pname,
            description=pdesc,
            play_mode="shuffle_one",
            play_count=2,
            lead_in_media_id=noon_toll_id,
            lead_in_gap_sec=2.0,
            items=tracks,
            now=now,
        )
        playlist_ids[slug] = (label, pname, pid, vol)
        print(f"Playlist '{pname}' (id={pid}, season={slug}): opener={noon_toll_id}, play_count=2, {len(tracks)} shuffled songs")

    # Remove legacy / superseded schedule rows so only the parish schedule remains
    for legacy_name in (
        "Sunday 10:00 AM Principal Service",
        "Daily 6:00 PM Evening Hymns",
        "Daily 12:00 PM Noon Tool",
    ):
        conn.execute("DELETE FROM schedules WHERE name = ?", (legacy_name,))
    conn.execute("DELETE FROM schedules WHERE name LIKE 'Sunday 10:00 AM — %'")
    conn.execute("DELETE FROM schedules WHERE name LIKE 'Daily 6:00 PM — %'")

    ordinary_pid = playlist_ids["ordinary"][2]
    noon_targets = [(slug, "playlist", pid, vol) for slug, (_label, _pname, pid, vol) in playlist_ids.items()]
    assert festive_peal_id is not None and lenten_toll_id is not None
    call_targets = [
        ("advent", "media", call_peal_id, 75),
        ("christmas", "media", festive_peal_id, 90),
        ("epiphany", "media", call_peal_id, 80),
        ("lent", "media", lenten_toll_id, 70),
        ("easter", "media", festive_peal_id, 90),
        ("pentecost", "media", call_peal_id, 85),
        ("ordinary", "media", call_peal_id, 80),
    ]

    _upsert_consolidated_schedule(
        conn,
        name="Sunday 8:00 AM Service Bell",
        days_of_week="6",
        time_hhmm="08:00",
        fallback_target_type="media",
        fallback_target_id=angelus_333_id,
        default_volume=80,
        priority=70,
        season_targets=[],
        now=now,
    )
    _upsert_consolidated_schedule(
        conn,
        name="Call to Worship (15 min before 10 AM)",
        days_of_week="3,6",
        time_hhmm="09:45",
        fallback_target_type="media",
        fallback_target_id=call_peal_id,
        default_volume=80,
        priority=70,
        season_targets=call_targets,
        now=now,
    )
    _upsert_consolidated_schedule(
        conn,
        name="Sunday 10:00 AM Service Bell",
        days_of_week="6",
        time_hhmm="10:00",
        fallback_target_type="media",
        fallback_target_id=angelus_333_id,
        default_volume=85,
        priority=70,
        season_targets=[],
        now=now,
    )
    _upsert_consolidated_schedule(
        conn,
        name="Thursday 10:00 AM Service Bell",
        days_of_week="3",
        time_hhmm="10:00",
        fallback_target_type="media",
        fallback_target_id=angelus_333_id,
        default_volume=80,
        priority=70,
        season_targets=[],
        now=now,
    )
    _upsert_consolidated_schedule(
        conn,
        name="Daily Noon Toll & Seasonal Hymns",
        days_of_week="0,1,2,3,4,5,6",
        time_hhmm="12:00",
        fallback_target_type="playlist",
        fallback_target_id=ordinary_pid,
        default_volume=80,
        priority=70,
        season_targets=noon_targets,
        now=now,
    )

    conn.execute("UPDATE clock_config SET enabled = 0 WHERE id = 1")
    conn.commit()
    conn.close()
    print("Consolidated seasonal playlists and schedules configured successfully.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Organize seasonal playlists and schedules by liturgical season.")
    parser.add_argument("--data-dir", required=True, type=Path, help="Path to data directory containing ecarillon.db")
    args = parser.parse_args()
    setup_seasonal(args.data_dir)


if __name__ == "__main__":
    main()
