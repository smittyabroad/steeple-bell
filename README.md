# Steeple Bell

Free, open-source church bell tower and carillon scheduling software designed to run on a ~$100 Raspberry Pi (or small Linux mini-PC) + USB/HAT DAC instead of $10,000+ proprietary carillon hardware.

Part of [The Joy Project](https://joy-project.org/steeple-bell/).

## Features

- **Tower Clock & Liturgical Schedules:** Quarter-hour Westminster chimes, full hour strikes, Angelus peals (3-3-3-9), wedding peals, solemn funeral tolls, and seasonal profile switching (Ordinary Time, Advent, Christmas, Lent, Easter).
- **408 Cleared Public-Domain & CC0 Hymns and Peals:**
  - **263** cleared Open Hymnal MIDIs (`public_domain_pack/OpenHymnal2026.11-midi-CLEARED.zip`)
  - **117** Mutopia Project PD/CC0 sacred hymns and Bach chorales (`public_domain_pack/Mutopia_PD_Collection/`)
  - **28** traditional tower clock chimes & English change-ringing peals (`public_domain_pack/Carillon_Peals_and_Chimes/`)
- **5 CC0 Bell & Organ SoundFonts + Built-In Synthesized Chimes:**
  - FreePats Tubular Bells (`FreePats_TubularBells_20241130.sf2`, CC0)
  - FreePats Church Pipe Organ (`FreePats_ChurchOrgan_20190924.sf2`, CC0)
  - VCSL Cathedral Tubular Bells 2, Choir Handchimes, and Glockenspiel Carillon (`public_domain_pack/VCSL_Bells/`, CC0)
  - Built-in additive-synthesis WAV chimes (`backend/data/builtin/`)
- **Browser Control Panel:** Manage schedules, liturgical calendar events, playlists, one-tap Quick Rings, audio preview, ALSA/DAC output settings, and WebAuthn passkeys (when served over HTTPS) from any device on your church LAN.
- **Offline-First & Self-Contained:** Runs locally in your bell closet or parish office with zero cloud dependencies, zero subscriptions, and zero telemetry.
- **Backups:** Built-in JSON/bundle backup and restore for schedules, playlists, and library metadata.

## Typical DIY Hardware (~$100)

- **Controller:** Raspberry Pi 4 or Pi 5 (or any small Linux host)
- **Audio Interface:** USB DAC (such as a FiiO USB DAC, with udev USB autosuspend rule in `deploy/99-fiio-dac.rules`) or Raspberry Pi DAC HAT
- **Storage & Power:** MicroSD card / SSD + power supply
- **Audio Connection:** Line-level 3.5 mm / RCA / XLR cable from the DAC output into your existing tower amplifier

## Quickstart (Local Development)

### 1. Clone the repository

```bash
git clone https://github.com/smittyabroad/steeple-bell.git
cd steeple-bell
```

### 2. Backend (FastAPI, Python >= 3.12)

Install system audio & synthesis packages first:
- **Debian / Ubuntu / Raspberry Pi OS:** install `fluid-soundfont-gm` *before* `fluidsynth`, plus `alsa-utils` and `ffmpeg`
- **Fedora:** `sudo dnf install -y alsa-utils ffmpeg-free fluidsynth fluid-soundfont-gm`

```bash
cd backend
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/uvicorn app.main:app --reload --port 8080
```

Run the backend test suite:

```bash
cd backend
.venv/bin/pytest
```

### 3. Frontend (React + Vite + Tailwind)

```bash
cd frontend
npm ci
npm run dev
```

Build production static assets:

```bash
cd frontend
npm run build
```

## Server Deployment (`systemd`)

See `deploy/` for Linux deployment files:
- `deploy/provision-server.sh` — installs system audio packages, USB DAC udev rule, firewall rule, and `systemd` unit on Fedora
- `deploy/ecarillon.service` — `systemd` unit running Uvicorn on port `8080` (update `User=` / `Group=` to match your Linux account)
- `deploy/deploy.sh` — builds the frontend and syncs to a target host (`./deploy/deploy.sh <host> [remote_user]`)

## Licensing & Audio Provenance

- **Software Code:** Licensed under the [MIT License](LICENSE).
- **Third-Party Notices & Audio Provenance:** Documented in [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md) and [`public_domain_pack/LICENSES.md`](public_domain_pack/LICENSES.md). Every bundled SoundFont and MIDI file is public domain, CC0, or original MIT-licensed synthesis output.
