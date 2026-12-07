import { useEffect, useState } from "react";
import { Bell, Cpu, RefreshCw, Save, Usb } from "lucide-react";
import { apiFetch } from "../api";
import type { AppSettings, AudioDevice, MediaItem } from "../types";

interface AudioSettingsViewProps {
  media: MediaItem[];
  onRefreshGlobal: () => void;
  onNotify: (msg: string, isError?: boolean) => void;
}

function scoreSoundNote(selectedId: string, soundfonts: MediaItem[]): string {
  if (!selectedId) {
    return "General MIDI piano and organ. Scores will not sound like bells.";
  }
  const name = soundfonts.find((sf) => String(sf.id) === selectedId)?.name.toLowerCase() ?? "";
  if (name.includes("handchime")) {
    return "Softer handbells. The best voice already on this tower for hymn scores.";
  }
  if (name.includes("glockenspiel")) {
    return "Bright and short. Harsher than the tubular bells.";
  }
  if (name.includes("cathedral")) {
    return "A second orchestral tubular-bell recording. Still a chime, not a cast tower bell.";
  }
  if (name.includes("church") || name.includes("organ")) {
    return "Pipe organ. Use this when a score should stay an organ piece instead of a bell.";
  }
  if (name.includes("tubular") || name.includes("freepats")) {
    return "Bright orchestral chimes. This is the harsh voice hymn scores use today.";
  }
  return "This voice is used for every score. Recordings ignore it and play as mixed.";
}

export function AudioSettingsView({ media, onRefreshGlobal, onNotify }: AudioSettingsViewProps) {
  const soundfonts = media.filter((m) => m.kind === "soundfont");
  const [settings, setSettings] = useState<AppSettings | null>(null);
  const [devices, setDevices] = useState<AudioDevice[]>([]);
  const [fiio, setFiio] = useState<AudioDevice | null>(null);

  async function load() {
    const [s, d] = await Promise.all([
      apiFetch<AppSettings>("/api/settings"),
      apiFetch<{ devices: AudioDevice[]; fiio: AudioDevice | null }>("/api/audio/devices"),
    ]);
    setSettings(s);
    setDevices(d.devices);
    setFiio(d.fiio);
  }

  useEffect(() => {
    void load();
  }, []);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    if (!settings) return;
    try {
      const updated = await apiFetch<AppSettings>("/api/settings", {
        method: "PUT",
        body: JSON.stringify(settings),
      });
      setSettings(updated);
      await load();
      onRefreshGlobal();
      onNotify("FiiO DAC & audio settings saved");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Failed to save settings", true);
    }
  }

  async function testBell() {
    try {
      await apiFetch("/api/audio/test", { method: "POST" });
      onRefreshGlobal();
      onNotify("Playing DAC test bell");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Test bell failed", true);
    }
  }

  if (!settings) return null;

  return (
    <div className="space-y-6">
      <section className="rounded-2xl border border-[#dcd2c0] bg-[#fdfbf6] p-5 shadow-xs">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <Usb className="h-5 w-5 text-[#8c6723]" />
            <div>
              <h2 className="font-serif text-xl font-semibold text-[#231d19]">
                FiiO USB DAC &amp; Audio Devices
              </h2>
              <p className="text-xs text-[#63584e]">
                Linux pins the FiiO by ALSA card name (never mutable card index) and prevents USB autosuspend.
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={load}
              className="inline-flex items-center gap-1.5 rounded-xl border border-[#d2c6b2] bg-[#f6f1e7] px-3 py-1.5 text-xs font-medium text-[#231d19] hover:bg-[#efe8da]"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              Scan Devices
            </button>
            <button
              type="button"
              onClick={testBell}
              className="inline-flex items-center gap-1.5 rounded-xl bg-[#7c2330] px-3.5 py-1.5 text-xs font-semibold text-[#fdfbf6] hover:bg-[#621a24]"
            >
              <Bell className="h-3.5 w-3.5" />
              Play Test Bell
            </button>
          </div>
        </div>

        <div className="mb-4 rounded-xl border border-[#e2d8c7] bg-[#f6f1e7]/70 p-3.5">
          {fiio ? (
            <div className="flex items-center justify-between">
              <div>
                <p className="text-sm font-semibold text-[#2d5a42]">FiiO DAC Detected: {fiio.name}</p>
                <p className="font-mono text-xs text-[#63584e]">
                  {fiio.id} {fiio.vendor_id ? `· USB VID ${fiio.vendor_id}` : ""}
                </p>
              </div>
              <span className="rounded-full bg-[#e8f2ec] px-2.5 py-0.5 text-xs font-medium text-[#2d5a42]">
                Ready
              </span>
            </div>
          ) : (
            <p className="text-sm text-[#8c6723]">
              No FiiO USB DAC detected right now (using {devices[0]?.name || "system default"}). Plug the FiiO into your
              bell controller and it will attach automatically.
            </p>
          )}
        </div>

        <div className="space-y-2 text-xs text-[#3d342c]">
          {devices.map((d) => (
            <div
              key={d.id}
              className="flex items-center justify-between rounded-lg border border-[#e2d8c7] bg-white px-3 py-2"
            >
              <span className="flex items-center gap-2">
                <Cpu className="h-3.5 w-3.5 text-[#63584e]" />
                {d.name}
              </span>
              <span className="font-mono text-[#63584e]">{d.id}</span>
            </div>
          ))}
        </div>
      </section>

      <section className="rounded-2xl border border-[#dcd2c0] bg-[#fdfbf6] p-5 shadow-xs">
        <h2 className="mb-4 font-serif text-xl font-semibold text-[#231d19]">
          DAC Wakeup &amp; Playback Tuning
        </h2>
        <form onSubmit={save} className="grid gap-4 sm:grid-cols-2">
          <div>
            <label htmlFor="set-dev" className="mb-1 block text-xs font-medium text-[#63584e]">
              Output Device Selection
            </label>
            <select
              id="set-dev"
              value={settings.audio_device}
              onChange={(e) => setSettings({ ...settings, audio_device: e.target.value })}
              className="w-full rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm"
            >
              <option value="auto">Auto (Prefer FiiO USB DAC)</option>
              {devices.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name} ({d.id})
                </option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="set-vid" className="mb-1 block text-xs font-medium text-[#63584e]">
              FiiO USB Vendor ID (Hex)
            </label>
            <input
              id="set-vid"
              value={settings.fiio_vid}
              onChange={(e) => setSettings({ ...settings, fiio_vid: e.target.value })}
              placeholder="2972"
              className="w-full rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 font-mono text-sm"
            />
          </div>

          <div>
            <label htmlFor="set-pre" className="mb-1 block text-xs font-medium text-[#63584e]">
              Sleep-Wake Pre-Roll Silence: {settings.preroll_ms} ms
            </label>
            <input
              id="set-pre"
              type="range"
              min={0}
              max={3000}
              step={50}
              value={settings.preroll_ms}
              onChange={(e) => setSettings({ ...settings, preroll_ms: Number(e.target.value) })}
              className="w-full"
            />
            <p className="mt-1 text-xs text-[#63584e]">
              Wakes the FiiO DAC and tower amplifier before the first bell strike to avoid clipped attacks.
            </p>
          </div>

          <div>
            <label htmlFor="set-tail" className="mb-1 block text-xs font-medium text-[#63584e]">
              Tail Padding Silence: {settings.tail_ms} ms
            </label>
            <input
              id="set-tail"
              type="range"
              min={0}
              max={3000}
              step={50}
              value={settings.tail_ms}
              onChange={(e) => setSettings({ ...settings, tail_ms: Number(e.target.value) })}
              className="w-full"
            />
            <p className="mt-1 text-xs text-[#63584e]">
              Prevents DAC shutdown pops while the last bell decays.
            </p>
          </div>

          <div>
            <label htmlFor="set-sf" className="mb-1 block text-xs font-medium text-[#63584e]">
              Default MIDI SoundFont (.sf2)
            </label>
            <select
              id="set-sf"
              value={settings.default_soundfont_id}
              onChange={(e) => setSettings({ ...settings, default_soundfont_id: e.target.value })}
              className="w-full rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm"
            >
              <option value="">System Default (FluidR3_GM.sf2 / Built-in Synth)</option>
              {soundfonts.map((sf) => (
                <option key={sf.id} value={String(sf.id)}>
                  {sf.name}
                </option>
              ))}
            </select>
            <p className="mt-1 text-xs text-[#63584e]">{scoreSoundNote(settings.default_soundfont_id, soundfonts)}</p>
          </div>

          <div className="flex flex-col justify-center gap-2.5">
            <label className="inline-flex cursor-pointer items-center gap-2.5 text-sm text-[#231d19]">
              <input
                type="checkbox"
                checked={settings.midi_bell_remap}
                onChange={(e) => setSettings({ ...settings, midi_bell_remap: e.target.checked })}
              />
              Remap MIDI tracks to Carillon / Tubular Bells voice
            </label>
            <label className="inline-flex cursor-pointer items-center gap-2.5 text-sm text-[#231d19]">
              <input
                type="checkbox"
                checked={settings.keepalive_enabled}
                onChange={(e) => setSettings({ ...settings, keepalive_enabled: e.target.checked })}
              />
              Enable silent keep-alive stream (Linux ALSA)
            </label>
          </div>

          <div className="sm:col-span-2">
            <button
              type="submit"
              className="inline-flex items-center gap-2 rounded-xl bg-[#7c2330] px-4 py-2 text-sm font-semibold text-[#fdfbf6] hover:bg-[#621a24]"
            >
              <Save className="h-4 w-4" />
              Save Audio Settings
            </button>
          </div>
        </form>
      </section>
    </div>
  );
}
