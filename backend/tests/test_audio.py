from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi.testclient import TestClient

from app.audio.linux_alsa import parse_proc_asound_cards
from app.audio.macos import MacOSAudioBackend
from app.audio.synth import (
    detect_bell_program,
    detect_sf2_key_range,
    parse_midi_notes,
    remap_midi_to_bells,
    seed_builtin_assets,
    write_simple_midi,
)
from app.config import Config
from app.db import init_db
from app.main import create_app


def test_builtin_synth_and_duration_probing(tmp_path: Path) -> None:
    cfg = Config(host="127.0.0.1", port=8080, data_dir=tmp_path, rp_id=None, origin=None, fiio_vid="2972")
    db = init_db(cfg)
    seed_builtin_assets(db, cfg)

    q1 = cfg.builtin_dir / "westminster_q1.wav"
    angelus = cfg.builtin_dir / "angelus_peal.mid"
    assert q1.exists() and q1.stat().st_size > 1000
    assert angelus.exists() and angelus.stat().st_size > 50

    backend = MacOSAudioBackend()
    wav_dur = asyncio.run(backend.probe_duration(q1, "audio"))
    mid_dur = asyncio.run(backend.probe_duration(angelus, "midi"))
    assert wav_dur > 3.0
    assert mid_dur > 10.0


def test_linux_alsa_fiio_card_pinning(tmp_path: Path) -> None:
    cards_sample = """ 0 [Intel          ]: HDA-Intel - HDA Intel
                      HDA Intel at 0xf5cf8000 irq 26
 1 [NVidia         ]: HDA-Intel - HDA NVidia
                      HDA NVidia at 0xfbffc000 irq 17
 2 [K3             ]: USB-Audio - FiiO K3
                      FiiO Corporation FiiO K3 at usb-0000:00:14.0-2, high speed
"""
    # Create mock sysfs USB vendor id for card2
    usb_dir = tmp_path / "usb_dev"
    sound_sub = usb_dir / "1-2:1.0" / "sound"
    sound_sub.mkdir(parents=True)
    (usb_dir / "idVendor").write_text("2972\n", encoding="utf-8")

    sys_sound = tmp_path / "sys_class_sound"
    sys_sound.mkdir()
    card2 = sys_sound / "card2"
    card2.mkdir()
    (card2 / "device").symlink_to(usb_dir / "1-2:1.0")

    devices = parse_proc_asound_cards(cards_sample, fiio_vid="2972", sys_sound_dir=sys_sound)
    assert len(devices) == 3

    fiio = [d for d in devices if d.is_fiio]
    assert len(fiio) == 1
    assert fiio[0].id == "plughw:CARD=K3,DEV=0"
    assert fiio[0].card_name == "K3"
    assert fiio[0].vendor_id == "2972"


def test_library_preview_endpoint_audio_midi_and_soundfont(tmp_path: Path) -> None:
    cfg = Config(host="127.0.0.1", port=8080, data_dir=tmp_path, rp_id="localhost", origin="http://localhost", fiio_vid="2972")
    app = create_app(cfg, start_background=False)
    with TestClient(app) as client:
        assert client.post("/api/auth/setup", json={"username": "admin", "password": "secret-password"}).status_code == 200
        items = client.get("/api/library").json()
        wav_item = next(m for m in items if m["kind"] == "audio")
        midi_item = next(m for m in items if m["kind"] == "midi")

        r_wav = client.get(f"/api/library/{wav_item['id']}/preview")
        assert r_wav.status_code == 200
        assert r_wav.headers["content-type"].startswith("audio/wav")
        assert r_wav.content[:4] == b"RIFF"

        r_midi = client.get(f"/api/library/{midi_item['id']}/preview")
        assert r_midi.status_code == 200
        assert r_midi.headers["content-type"].startswith("audio/wav")
        assert r_midi.content[:4] == b"RIFF"
        assert len(r_midi.content) > 1000

        # Upload a dummy .sf2 file and ensure preview returns 400
        r_up = client.post(
            "/api/library/upload",
            files={"file": ("bells.sf2", b"RIFF0000sfbk", "application/octet-stream")},
            data={"category": "Other"},
        )
        assert r_up.status_code == 200
        sf_id = r_up.json()["id"]
        assert client.get(f"/api/library/{sf_id}/preview").status_code == 400


def test_midi_bell_remap_and_sf2_detection(tmp_path: Path) -> None:
    src = tmp_path / "piano.mid"
    dst = tmp_path / "bells.mid"
    write_simple_midi(src, [(0.0, 60, 100), (0.5, 64, 100)])
    remap_midi_to_bells(src, dst, program=16)
    assert dst.exists() and dst.read_bytes()[:4] == b"MThd"
    assert bytes([0xC0, 16]) in dst.read_bytes()

    sf = (
        Path(__file__).resolve().parent.parent.parent
        / "public_domain_pack"
        / "FreePats_TubularBells"
        / "FreePats_TubularBells_20241130.sf2"
    )
    assert sf.exists(), "bundled CC0 FreePats Tubular Bells Full SoundFont is missing"
    # Single-instrument SoundFont: its only preset is bank 0, preset 0.
    assert detect_bell_program(sf) == 0

    organ_sf = (
        Path(__file__).resolve().parent.parent.parent
        / "public_domain_pack"
        / "FreePats_ChurchOrgan"
        / "FreePats_ChurchOrgan_20190924.sf2"
    )
    if organ_sf.exists():
        assert detect_bell_program(organ_sf) == 0


def test_playlist_rotate_shuffle_lead_in_and_migration(tmp_path: Path) -> None:
    import sqlite3
    from app.audio.base import PlaybackManager

    # Simulate legacy playlists table missing new columns
    legacy_db_path = tmp_path / "ecarillon.db"
    lconn = sqlite3.connect(str(legacy_db_path))
    lconn.executescript(
        """
        CREATE TABLE playlists (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );
        """
    )
    lconn.commit()
    lconn.close()

    cfg = Config(host="127.0.0.1", port=8080, data_dir=tmp_path, rp_id=None, origin=None, fiio_vid="2972")
    db = init_db(cfg)
    seed_builtin_assets(db, cfg)
    pm = PlaybackManager(db, cfg, MacOSAudioBackend())

    with db.session() as conn:
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(playlists)").fetchall()}
        assert {"play_mode", "play_count", "lead_in_media_id", "lead_in_gap_sec", "rotation_index", "last_played_media_id"} <= cols

        media_rows = conn.execute("SELECT id, name FROM media_items ORDER BY id ASC LIMIT 4").fetchall()
        lead_id = media_rows[0]["id"]
        pool_ids = [r["id"] for r in media_rows[1:4]]

        cur = conn.execute(
            """
            INSERT INTO playlists (name, description, play_mode, lead_in_media_id, lead_in_gap_sec, created_at)
            VALUES ('Noon Rotating', 'Toll + rotating hymn', 'rotate_one', ?, 1.5, '2026-12-02T00:00:00Z')
            """,
            (lead_id,),
        )
        rot_pl_id = cur.lastrowid
        assert rot_pl_id is not None
        for idx, mid in enumerate(pool_ids):
            conn.execute(
                "INSERT INTO playlist_items (playlist_id, media_id, position, gap_sec) VALUES (?, ?, ?, 2.0)",
                (rot_pl_id, mid, idx),
            )

        # Consecutive triggers should always start with lead_in and rotate through pool_ids
        seen_second: list[int] = []
        for _ in range(4):
            _pl, q = pm.resolve_playlist_queue(conn, rot_pl_id)
            assert len(q) == 2
            assert q[0]["id"] == lead_id
            assert q[0]["gap_sec"] == 1.5
            seen_second.append(q[1]["id"])
        assert seen_second == [pool_ids[0], pool_ids[1], pool_ids[2], pool_ids[0]]

        # shuffle_one should never immediately repeat when pool has >1 tracks
        cur2 = conn.execute(
            """
            INSERT INTO playlists (name, description, play_mode, lead_in_media_id, lead_in_gap_sec, created_at)
            VALUES ('Noon Shuffled', 'Toll + shuffled hymn', 'shuffle_one', ?, 2.0, '2026-12-02T00:00:00Z')
            """,
            (lead_id,),
        )
        shuf_pl_id = cur2.lastrowid
        assert shuf_pl_id is not None
        for idx, mid in enumerate(pool_ids[:2]):
            conn.execute(
                "INSERT INTO playlist_items (playlist_id, media_id, position, gap_sec) VALUES (?, ?, ?, 2.0)",
                (shuf_pl_id, mid, idx),
            )
        picks: list[int] = []
        for _ in range(6):
            _pl, q = pm.resolve_playlist_queue(conn, shuf_pl_id)
            assert q[0]["id"] == lead_id
            picks.append(q[1]["id"])
        for a, b in zip(picks, picks[1:]):
            assert a != b

        # shuffle_one with play_count=2 returns [lead_in, songA, songB] with 2 distinct songs and no immediate repeat
        cur3 = conn.execute(
            """
            INSERT INTO playlists (name, description, play_mode, play_count, lead_in_media_id, lead_in_gap_sec, created_at)
            VALUES ('Noon 2 Hymns', '12toll + 2 shuffled hymns', 'shuffle_one', 2, ?, 2.0, '2026-12-02T00:00:00Z')
            """,
            (lead_id,),
        )
        shuf2_pl_id = cur3.lastrowid
        assert shuf2_pl_id is not None
        for idx, mid in enumerate(pool_ids):
            conn.execute(
                "INSERT INTO playlist_items (playlist_id, media_id, position, gap_sec) VALUES (?, ?, ?, 2.0)",
                (shuf2_pl_id, mid, idx),
            )
        prev_last: int | None = None
        for _ in range(5):
            _pl, q = pm.resolve_playlist_queue(conn, shuf2_pl_id)
            assert len(q) == 3
            assert q[0]["id"] == lead_id
            assert q[1]["id"] != q[2]["id"]
            if prev_last is not None:
                assert prev_last not in (q[1]["id"], q[2]["id"])
            prev_last = q[2]["id"]

        # rotate_one with play_count=2 advances rotation window by 2 each trigger
        conn.execute("UPDATE playlists SET play_count = 2, rotation_index = 0 WHERE id = ?", (rot_pl_id,))
        _pl, q_rot1 = pm.resolve_playlist_queue(conn, rot_pl_id)
        _pl, q_rot2 = pm.resolve_playlist_queue(conn, rot_pl_id)
        assert [x["id"] for x in q_rot1] == [lead_id, pool_ids[0], pool_ids[1]]
        assert [x["id"] for x in q_rot2] == [lead_id, pool_ids[2], pool_ids[0]]


def test_sf2_key_range_detection_and_octave_folding(tmp_path: Path) -> None:
    fp_sf = (
        Path(__file__).resolve().parent.parent.parent
        / "public_domain_pack"
        / "FreePats_TubularBells"
        / "FreePats_TubularBells_20241130.sf2"
    )
    vcsl_sf = (
        Path(__file__).resolve().parent.parent.parent
        / "public_domain_pack"
        / "VCSL_Bells"
        / "VCSL_Cathedral_Tubular_Bells_2_CC0.sf2"
    )
    assert detect_sf2_key_range(fp_sf) == (57, 85)
    assert detect_sf2_key_range(vcsl_sf) == (0, 127)

    src = tmp_path / "low_toll.mid"
    dst = tmp_path / "folded_toll.mid"
    # D3=50, G3=55 (both below FreePats A3=57) and E4=64 (in range)
    write_simple_midi(src, [(0.0, 50, 90), (1.0, 55, 90), (2.0, 64, 90)])
    remap_midi_to_bells(src, dst, program=0, key_range=(57, 85))
    events, _dur = parse_midi_notes(dst)
    assert [ev.note for ev in events] == [62, 67, 64]

