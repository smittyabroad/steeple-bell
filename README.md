# Steeple Bell

Steeple Bell is free church bell and carillon scheduling software built to replace $10,000+ proprietary tower boxes. Plug a ~$100 Raspberry Pi and USB DAC into your existing tower amplifier, and control everything from a browser on your parish Wi-Fi.

Hear samples and see the full overview at [joy-project.org/steeple-bell](https://joy-project.org/steeple-bell/).

## What it does

- **Clock chimes and tolls:** Runs quarter-hour Westminster chimes, hour strikes, Angelus peals, wedding peals, and funeral tolls.
- **Seasonal schedules:** Keeps separate playlists and ring times for Ordinary Time, Advent, Christmas, Lent, and Easter, plus one-tap quick rings from your phone.
- **408 public-domain hymns and peals:** Includes cleared Open Hymnal MIDIs, Mutopia sacred chorales, and traditional clock chimes and change-ringing peals.
- **Five CC0 bell and organ voices:** Renders MIDI in real time through FluidSynth using bundled tubular bell, handchime, glockenspiel, and pipe organ SoundFonts.
- **Runs offline:** Everything lives locally on your bell controller with no subscriptions, no cloud dependency, and one-click JSON backups.

## What you need

- A Raspberry Pi 4 or 5 (or any small Linux computer) with power supply and microSD card
- A USB DAC or Pi DAC HAT (a udev rule for FiiO USB DACs is included in `deploy/`)
- An audio cable from the DAC into the Aux or Line-In input on your bell tower amplifier

## Getting started

Install system audio packages first (`fluid-soundfont-gm` before `fluidsynth`, plus `alsa-utils` and `ffmpeg` on Debian/Raspberry Pi OS), then clone and build:

```bash
git clone https://github.com/smittyabroad/steeple-bell.git
cd steeple-bell

cd frontend && npm ci && npm run build && cd ..
cd backend && python3 -m venv .venv && .venv/bin/pip install -e .
.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8080
```

See `deploy/` for the included `systemd` unit, udev rule, and server setup script.

## License

Code is released under the [MIT License](LICENSE). Provenance and public-domain/CC0 licenses for all bundled SoundFonts and MIDIs are listed in [`public_domain_pack/LICENSES.md`](public_domain_pack/LICENSES.md) and [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).
