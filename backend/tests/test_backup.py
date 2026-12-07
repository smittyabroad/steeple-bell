from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from urllib.parse import unquote

from fastapi.testclient import TestClient

from app.config import Config
from app.main import create_app


def _make_client(tmp_path: Path) -> TestClient:
    cfg = Config(
        host="127.0.0.1",
        port=8080,
        data_dir=tmp_path,
        rp_id="localhost",
        origin="http://localhost",
        fiio_vid="2972",
    )
    app = create_app(cfg, start_background=False)
    return TestClient(app)


def _minimal_midi_bytes() -> bytes:
    # Minimal valid SMF header + single track with note on/off and end-of-track
    return (
        b"MThd\x00\x00\x00\x06\x00\x00\x00\x01\x01\xe0"
        b"MTrk\x00\x00\x00\x0b\x00\x90\x3c\x40\x60\x80\x3c\x00\x00\xff\x2f\x00"
    )


def test_backup_requires_authentication(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        assert client.get("/api/backup/summary").status_code == 401
        assert client.get("/api/backup/schedule").status_code == 401
        assert client.get("/api/backup/music").status_code == 401
        assert client.get("/api/backup/full").status_code == 401
        assert client.get("/api/library/1/download").status_code == 401


def test_backup_schedule_music_full_and_track_download(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        assert (
            client.post(
                "/api/auth/setup",
                json={"username": "belladmin", "password": "secret-password"},
            ).status_code
            == 200
        )

        # Upload custom audio, two MIDI hymns with the same title in the same category, and a SoundFont
        audio_bytes = b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 28
        up_audio = client.post(
            "/api/library/upload",
            data={"name": "Sunday Prelude: Toll", "category": "Service Bells"},
            files={"file": ("prelude.wav", audio_bytes, "audio/wav")},
        )
        assert up_audio.status_code == 200
        audio_id = up_audio.json()["id"]

        midi_bytes_1 = _minimal_midi_bytes()
        up_midi_1 = client.post(
            "/api/library/upload",
            data={"name": "O Come Emmanuel", "category": "Advent"},
            files={"file": ("emmanuel1.mid", midi_bytes_1, "audio/midi")},
        )
        assert up_midi_1.status_code == 200
        midi1_id = up_midi_1.json()["id"]

        midi_bytes_2 = _minimal_midi_bytes() + b""
        up_midi_2 = client.post(
            "/api/library/upload",
            data={"name": "O Come Emmanuel", "category": "Advent"},
            files={"file": ("emmanuel2.mid", midi_bytes_2, "audio/midi")},
        )
        assert up_midi_2.status_code == 200
        midi2_id = up_midi_2.json()["id"]

        sf_bytes = b"RIFF0000sfbk" + b"\x00" * 16
        up_sf = client.post(
            "/api/library/upload",
            data={"name": "Cathedral Bells SF2", "category": "SoundFonts"},
            files={"file": ("cathedral.sf2", sf_bytes, "application/octet-stream")},
        )
        assert up_sf.status_code == 200
        sf_id = up_sf.json()["id"]

        # Set default soundfont
        assert (
            client.put("/api/settings", json={"default_soundfont_id": str(sf_id)}).status_code == 200
        )

        # Create playlist
        pl_res = client.post(
            "/api/playlists",
            json={
                "name": "Advent Noon",
                "description": "Seasonal hymns",
                "play_mode": "rotate_one",
                "play_count": 1,
                "lead_in_media_id": audio_id,
                "lead_in_gap_sec": 2.0,
                "items": [
                    {"media_id": midi1_id, "gap_sec": 1.5},
                    {"media_id": midi2_id, "gap_sec": 1.0},
                ],
            },
        )
        assert pl_res.status_code == 200
        pl_id = pl_res.json()["id"]

        # Create schedule with seasonal targets
        sched_res = client.post(
            "/api/schedules",
            json={
                "name": "Noon Angelus",
                "enabled": True,
                "days_of_week": "0,1,2,3,4,5,6",
                "time_hhmm": "12:00",
                "target_type": "playlist",
                "target_id": pl_id,
                "profile_slug": "all",
                "volume": 85,
                "priority": 60,
                "season_targets": [
                    {
                        "profile_slug": "advent",
                        "target_type": "media",
                        "target_id": midi1_id,
                        "volume": 75,
                    }
                ],
            },
        )
        assert sched_res.status_code == 200

        # Create calendar override, mute window, and quick ring
        ov_res = client.post(
            "/api/calendar/overrides",
            json={
                "name": "Christmas Eve",
                "date_mmdd_or_iso": "12-24",
                "is_annual": True,
                "override_type": "event",
                "time_hhmm": "23:00",
                "target_type": "playlist",
                "target_id": pl_id,
                "volume": 90,
            },
        )
        assert ov_res.status_code == 200

        mw_res = client.post(
            "/api/calendar/mutes",
            json={
                "name": "Overnight Quiet",
                "enabled": True,
                "is_recurring": True,
                "days_of_week": "0,1,2,3,4,5,6",
                "start_time": "22:00",
                "end_time": "07:00",
            },
        )
        assert mw_res.status_code == 200

        qr_res = client.post(
            "/api/quick-rings",
            json={
                "name": "Memorial Toll",
                "icon": "bell",
                "target_type": "toll",
                "target_id": audio_id,
                "toll_count": 3,
                "toll_interval_sec": 3.0,
                "volume": 80,
                "position": 0,
            },
        )
        assert qr_res.status_code == 200

        # 1. Summary check
        sum_res = client.get("/api/backup/summary")
        assert sum_res.status_code == 200
        summary = sum_res.json()
        assert summary["schedule_count"] == 1
        assert summary["playlist_count"] == 1
        assert summary["override_count"] == 1
        assert summary["mute_window_count"] == 1
        assert summary["quick_ring_count"] == len(client.get("/api/quick-rings").json())
        assert summary["quick_ring_count"] >= 1
        assert summary["music_count"] == 3
        assert summary["music_bytes"] == len(audio_bytes) + len(midi_bytes_1) + len(midi_bytes_2)
        assert summary["soundfont_count"] == 1
        assert summary["soundfont_bytes"] == len(sf_bytes)
        assert summary["builtin_count"] >= 1
        assert summary["builtin_bytes"] > 0

        # 2. Schedule JSON backup
        sched_bk = client.get("/api/backup/schedule")
        assert sched_bk.status_code == 200
        assert "application/json" in sched_bk.headers["content-type"]
        cd = sched_bk.headers["content-disposition"]
        assert "attachment" in cd and ".json" in cd
        payload = sched_bk.json()
        assert payload["format"] == "ecarillon-backup"
        assert payload["version"] == 1
        assert payload["scope"] == "schedule"
        assert len(payload["schedules"]) == 1
        assert payload["schedules"][0]["name"] == "Noon Angelus"
        assert payload["schedules"][0]["target_name"] == "Advent Noon"
        assert len(payload["schedules"][0]["season_targets"]) == 1
        assert payload["schedules"][0]["season_targets"][0]["target_name"] == "O Come Emmanuel"
        assert len(payload["playlists"]) == 1
        assert payload["playlists"][0]["lead_in_media_name"] == "Sunday Prelude: Toll"
        assert len(payload["playlists"][0]["items"]) == 2
        assert len(payload["calendar_overrides"]) == 1
        assert len(payload["mute_windows"]) == 1
        assert len(payload["quick_rings"]) == summary["quick_ring_count"]
        assert any(qr["name"] == "Memorial Toll" for qr in payload["quick_rings"])
        assert payload["clock_config"] is not None
        assert payload["settings"]["default_soundfont_name"] == "Cathedral Bells SF2"
        assert len(payload["media_catalog"]) >= 4
        # Ensure no auth/user secrets are exported
        raw_text = sched_bk.text.lower()
        for forbidden in ('"users"', '"password_hash"', '"passkeys"', '"sessions"'):
            assert forbidden not in raw_text

        # 3. Music ZIP backup (all)
        music_bk = client.get("/api/backup/music")
        assert music_bk.status_code == 200
        assert "application/zip" in music_bk.headers["content-type"]
        assert ".zip" in music_bk.headers["content-disposition"]
        with zipfile.ZipFile(io.BytesIO(music_bk.content)) as zf:
            names = set(zf.namelist())
            assert "manifest.json" in names
            assert "README.txt" in names
            assert "music/Service Bells/Sunday Prelude- Toll.wav" in names
            assert "music/Advent/O Come Emmanuel.mid" in names
            assert "music/Advent/O Come Emmanuel (2).mid" in names
            assert "music/SoundFonts/Cathedral Bells SF2.sf2" in names
            manifest = json.loads(zf.read("manifest.json"))
            assert manifest["format"] == "ecarillon-music-backup"
            assert manifest["item_count"] == len(
                [n for n in names if n.startswith("music/")]
            )
            assert zf.read("music/Service Bells/Sunday Prelude- Toll.wav") == audio_bytes

        # 4. Music ZIP backup excluding built-ins and SoundFonts
        music_user_only = client.get(
            "/api/backup/music?include_builtin=false&include_soundfonts=false"
        )
        assert music_user_only.status_code == 200
        with zipfile.ZipFile(io.BytesIO(music_user_only.content)) as zf:
            music_entries = sorted(n for n in zf.namelist() if n.startswith("music/"))
            assert music_entries == [
                "music/Advent/O Come Emmanuel (2).mid",
                "music/Advent/O Come Emmanuel.mid",
                "music/Service Bells/Sunday Prelude- Toll.wav",
            ]

        # 5. Music ZIP backup filtered by category
        music_cat = client.get("/api/backup/music?category=Advent")
        assert music_cat.status_code == 200
        assert "advent" in music_cat.headers["content-disposition"].lower()
        with zipfile.ZipFile(io.BytesIO(music_cat.content)) as zf:
            music_entries = sorted(n for n in zf.namelist() if n.startswith("music/"))
            assert music_entries == [
                "music/Advent/O Come Emmanuel (2).mid",
                "music/Advent/O Come Emmanuel.mid",
            ]

        # 6. Full backup ZIP (schedule + music)
        full_bk = client.get("/api/backup/full")
        assert full_bk.status_code == 200
        assert "application/zip" in full_bk.headers["content-type"]
        assert ".zip" in full_bk.headers["content-disposition"]
        with zipfile.ZipFile(io.BytesIO(full_bk.content)) as zf:
            names = set(zf.namelist())
            assert "schedule-backup.json" in names
            assert "README.txt" in names
            assert "music/Advent/O Come Emmanuel.mid" in names
            full_sched = json.loads(zf.read("schedule-backup.json"))
            assert full_sched["scope"] == "full"
            by_id = {m["id"]: m for m in full_sched["media_catalog"]}
            assert (
                by_id[audio_id]["archive_path"]
                == "music/Service Bells/Sunday Prelude- Toll.wav"
            )

        # 7. Single-track download
        dl = client.get(f"/api/library/{audio_id}/download")
        assert dl.status_code == 200
        assert dl.content == audio_bytes
        assert "Sunday Prelude- Toll.wav" in unquote(dl.headers["content-disposition"])
