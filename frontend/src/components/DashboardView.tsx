import { useState } from "react";
import { Bell, Clock, Play, Plus, Square, Trash2, Volume2 } from "lucide-react";
import { apiFetch } from "../api";
import type { DashboardStatus, MediaItem, Playlist, QuickRing } from "../types";
import { ModalDialog } from "./ModalDialog";
import { PreviewButton } from "./PreviewButton";

interface DashboardViewProps {
  status: DashboardStatus;
  media: MediaItem[];
  playlists: Playlist[];
  quickRings: QuickRing[];
  previewKey: string | null;
  onPreviewMedia: (item: MediaItem) => void;
  onPreviewPlaylist: (playlist: Playlist) => void;
  onRefresh: () => void;
  onNotify: (msg: string, isError?: boolean) => void;
}

function formatCountdown(sec: number): string {
  if (sec <= 0) return "Imminent";
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = sec % 60;
  if (h > 0) return `${h}h ${m}m`;
  if (m > 0) return `${m}m ${s}s`;
  return `${s}s`;
}

export function DashboardView({
  status,
  media,
  playlists,
  quickRings,
  previewKey,
  onPreviewMedia,
  onPreviewPlaylist,
  onRefresh,
  onNotify,
}: DashboardViewProps) {
  const playableMedia = media.filter((m) => m.kind !== "soundfont");
  const [tollMediaId, setTollMediaId] = useState<number>(() => playableMedia[0]?.id ?? 1);
  const [tollCount, setTollCount] = useState(3);
  const [tollInterval, setTollInterval] = useState(3.0);
  const [tollVolume, setTollVolume] = useState(85);

  const [singleTarget, setSingleTarget] = useState<string>(() =>
    playableMedia[0] ? `media:${playableMedia[0].id}` : ""
  );

  // Quick-ring modal
  const [qrOpen, setQrOpen] = useState(false);
  const [qrName, setQrName] = useState("");
  const [qrType, setQrType] = useState<"media" | "playlist" | "toll">("media");
  const [qrTargetId, setQrTargetId] = useState<number>(playableMedia[0]?.id ?? 1);
  const [qrCount, setQrCount] = useState(3);
  const [qrInterval, setQrInterval] = useState(3.0);
  const [qrVol, setQrVol] = useState(85);

  async function triggerQuick(id: number) {
    try {
      await apiFetch(`/api/ring/quick/${id}`, { method: "POST" });
      onRefresh();
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Failed to ring", true);
    }
  }

  async function triggerToll(e: React.FormEvent) {
    e.preventDefault();
    try {
      await apiFetch("/api/ring/toll", {
        method: "POST",
        body: JSON.stringify({
          media_id: Number(tollMediaId || playableMedia[0]?.id),
          count: tollCount,
          interval_sec: tollInterval,
          volume: tollVolume,
        }),
      });
      onRefresh();
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Failed to toll", true);
    }
  }

  async function triggerSingle() {
    const val = singleTarget || (playableMedia[0] ? `media:${playableMedia[0].id}` : "");
    if (!val) return;
    const [kind, rawId] = val.split(":");
    try {
      if (kind === "playlist") {
        await apiFetch(`/api/ring/playlist/${rawId}`, { method: "POST" });
      } else {
        await apiFetch(`/api/ring/media/${rawId}`, { method: "POST" });
      }
      onRefresh();
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Playback failed", true);
    }
  }

  async function createQuickRing(e: React.FormEvent) {
    e.preventDefault();
    try {
      await apiFetch("/api/quick-rings", {
        method: "POST",
        body: JSON.stringify({
          name: qrName,
          icon: "bell",
          target_type: qrType,
          target_id: Number(qrTargetId),
          toll_count: qrType === "toll" ? qrCount : 1,
          toll_interval_sec: qrInterval,
          volume: qrVol,
          position: quickRings.length,
        }),
      });
      setQrOpen(false);
      setQrName("");
      onRefresh();
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Could not save quick ring", true);
    }
  }

  async function removeQuickRing(id: number) {
    try {
      await apiFetch(`/api/quick-rings/${id}`, { method: "DELETE" });
      onRefresh();
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Delete failed", true);
    }
  }

  const serverDt = new Date(status.server_time);
  const COLOR_DOT: Record<string, string> = {
    purple: "#5b3a70",
    white: "#b38b37",
    green: "#2b5b42",
    red: "#8b1e2b",
    black: "#2a2623",
  };

  return (
    <div className="space-y-6">
      {/* Editorial Sanctuary Header */}
      <section className="rounded-2xl border border-[#dfd6c6] bg-[#fdfbf6] px-6 py-5 shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <p className="text-xs font-medium uppercase tracking-widest text-[#8c6723]">
              {serverDt.toLocaleDateString([], {
                weekday: "long",
                month: "long",
                day: "numeric",
                year: "numeric",
              })}
            </p>
            <div className="mt-1 flex flex-wrap items-baseline gap-3">
              <span className="font-serif text-4xl font-semibold tabular-nums text-[#231d19]">
                {serverDt.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}
              </span>
              <span className="inline-flex items-center gap-1.5 rounded-full border border-[#d9c7a3] bg-[#f3ead6]/80 px-3 py-0.5 text-xs font-medium text-[#6f4f16]">
                <span
                  className="h-2 w-2 rounded-full"
                  style={{ backgroundColor: COLOR_DOT[status.profile.color || "green"] || "#2b5b42" }}
                />
                {status.profile.name}
                {status.profile.tradition_name ? ` · ${status.profile.tradition_name}` : ""}
              </span>
            </div>
          </div>
          <div className="text-right">
            <p className="text-xs uppercase tracking-wider text-[#63584e]">FiiO / Audio Output</p>
            <p className="mt-0.5 font-serif text-base font-medium text-[#231d19]">
              {status.fiio ? status.fiio.name : status.devices[0]?.name || "System Default"}
            </p>
          </div>
        </div>
      </section>

      {/* Top Status Cards */}
      <div className="grid gap-4 md:grid-cols-2">
        <section className="rounded-2xl border border-[#dcd2c0] bg-[#fdfbf6] p-5 shadow-xs">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold uppercase tracking-wider text-[#63584e]">
              Tower Playback
            </h2>
            {status.playback.playing ? (
              <span className="inline-flex items-center gap-1.5 rounded-full border border-[#7c2330]/25 bg-[#f6e8ea] px-2.5 py-0.5 text-xs font-medium text-[#7c2330]">
                <span className="h-2 w-2 animate-pulse rounded-full bg-[#7c2330]" />
                Ringing
              </span>
            ) : (
              <span className="rounded-full bg-[#efe8da] px-2.5 py-0.5 text-xs font-medium text-[#63584e]">
                Idle
              </span>
            )}
          </div>

          {status.playback.playing ? (
            <div className="mt-4 space-y-3">
              <div>
                <p className="font-serif text-xl font-semibold text-[#7c2330]">
                  {status.playback.title}
                </p>
                <p className="text-sm text-[#63584e]">
                  {status.playback.progress_label || `Source: ${status.playback.source}`}
                </p>
              </div>
              <button
                type="button"
                onClick={async () => {
                  await apiFetch("/api/stop", { method: "POST" });
                  onRefresh();
                }}
                className="inline-flex items-center gap-2 rounded-xl bg-[#9b2226] px-4 py-2 text-sm font-semibold text-white hover:bg-[#7f1b1e]"
              >
                <Square className="h-4 w-4 fill-current" />
                Silence Now
              </button>
            </div>
          ) : (
            <div className="mt-4">
              <p className="font-serif text-lg text-[#231d19]">Tower is quiet and standing by.</p>
              <p className="mt-1 text-xs text-[#63584e]">
                {status.muted
                  ? `Muted: ${status.mute_reason || "Active"}`
                  : `Active Season: ${status.profile.name}${status.profile.is_silent ? " (Silent)" : ""}`}
              </p>
            </div>
          )}
        </section>

        <section className="rounded-2xl border border-[#dcd2c0] bg-[#fdfbf6] p-5 shadow-xs">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold uppercase tracking-wider text-[#63584e]">
              Next Scheduled Chime
            </h2>
            <Clock className="h-4 w-4 text-[#8c6723]" />
          </div>
          {status.next_event ? (
            <div className="mt-4">
              <p className="font-serif text-xl font-semibold text-[#231d19]">
                {status.next_event.title}
              </p>
              <div className="mt-1.5 flex items-center gap-3 text-sm text-[#63584e]">
                <span className="tabular-nums">
                  {new Date(status.next_event.scheduled_at).toLocaleTimeString([], {
                    hour: "numeric",
                    minute: "2-digit",
                  })}
                </span>
                <span className="rounded-md border border-[#d9c7a3] bg-[#f3ead6] px-2 py-0.5 text-xs font-semibold tabular-nums text-[#6f4f16]">
                  in {formatCountdown(status.next_event.seconds_until)}
                </span>
              </div>
            </div>
          ) : (
            <p className="mt-4 text-sm text-[#63584e]">
              No automatic chimes scheduled in the next 48 hours (or currently silenced).
            </p>
          )}
        </section>
      </div>

      {/* Quick Rings */}
      <section className="rounded-2xl border border-[#dcd2c0] bg-[#fdfbf6] p-5 shadow-xs">
        <div className="mb-4 flex items-center justify-between">
          <div>
            <h2 className="font-serif text-xl font-semibold text-[#231d19]">Quick Ring</h2>
            <p className="text-xs text-[#63584e]">One-click manual tower ringing</p>
          </div>
          <button
            type="button"
            onClick={() => {
              setQrTargetId(playableMedia[0]?.id ?? 1);
              setQrOpen(true);
            }}
            className="inline-flex items-center gap-1.5 rounded-xl border border-[#d2c6b2] bg-[#f6f1e7] px-3 py-1.5 text-xs font-medium text-[#231d19] hover:bg-[#efe8da]"
          >
            <Plus className="h-3.5 w-3.5" />
            Add Quick Ring
          </button>
        </div>

        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {quickRings.map((qr) => (
            <div
              key={qr.id}
              className="group relative flex items-center justify-between rounded-xl border border-[#e2d8c7] bg-[#f6f1e7]/65 p-3.5 transition hover:border-[#7c2330]/45 hover:bg-[#fdfbf6]"
            >
              <button
                type="button"
                onClick={() => triggerQuick(qr.id)}
                className="flex flex-1 items-center gap-3 text-left"
              >
                <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-[#f6e8ea] text-[#7c2330]">
                  <Bell className="h-5 w-5" />
                </span>
                <div className="min-w-0">
                  <p className="truncate font-serif text-base font-medium text-[#231d19]">
                    {qr.name}
                  </p>
                  <p className="text-xs text-[#63584e]">
                    {qr.target_type === "toll"
                      ? `${qr.toll_count}× every ${qr.toll_interval_sec}s`
                      : qr.target_type}{" "}
                    · {qr.volume}%
                  </p>
                </div>
              </button>
              <button
                type="button"
                onClick={() => removeQuickRing(qr.id)}
                aria-label={`Remove ${qr.name}`}
                className="ml-2 rounded-lg p-1.5 text-[#8a7c6d] opacity-0 transition hover:bg-[#efe8da] hover:text-[#9b2226] group-hover:opacity-100 focus:opacity-100"
              >
                <Trash2 className="h-4 w-4" />
              </button>
            </div>
          ))}
        </div>
      </section>

      {/* Strike / Toll Tool & Play Any */}
      <div className="grid gap-4 lg:grid-cols-2">
        <section className="rounded-2xl border border-[#dcd2c0] bg-[#fdfbf6] p-5 shadow-xs">
          <h2 className="font-serif text-xl font-semibold text-[#231d19]">Strike / Toll Bell</h2>
          <p className="mb-4 text-xs text-[#63584e]">
            Ring a single bell sound a set number of times with custom spacing.
          </p>
          <form onSubmit={triggerToll} className="grid gap-3 sm:grid-cols-2">
            <div className="sm:col-span-2">
              <label htmlFor="toll-bell" className="mb-1 block text-xs font-medium text-[#63584e]">
                Bell Sound
              </label>
              <div className="flex items-center gap-2">
                <select
                  id="toll-bell"
                  value={tollMediaId}
                  onChange={(e) => setTollMediaId(Number(e.target.value))}
                  className="min-w-0 flex-1 rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm text-[#231d19]"
                >
                  {playableMedia.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.name} ({m.kind.toUpperCase()})
                    </option>
                  ))}
                </select>
                <PreviewButton
                  compact
                  active={previewKey === `media:${tollMediaId}`}
                  disabled={!playableMedia.length}
                  onClick={() => {
                    const found = playableMedia.find((m) => m.id === Number(tollMediaId));
                    if (found) onPreviewMedia(found);
                  }}
                />
              </div>
            </div>
            <div>
              <label htmlFor="toll-count" className="mb-1 block text-xs font-medium text-[#63584e]">
                Strikes (1–100)
              </label>
              <input
                id="toll-count"
                type="number"
                min={1}
                max={100}
                value={tollCount}
                onChange={(e) => setTollCount(Number(e.target.value))}
                className="w-full rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm text-[#231d19]"
              />
            </div>
            <div>
              <label htmlFor="toll-interval" className="mb-1 block text-xs font-medium text-[#63584e]">
                Interval (sec)
              </label>
              <input
                id="toll-interval"
                type="number"
                min={0.5}
                max={60}
                step={0.5}
                value={tollInterval}
                onChange={(e) => setTollInterval(Number(e.target.value))}
                className="w-full rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm text-[#231d19]"
              />
            </div>
            <div className="sm:col-span-2 flex items-center gap-3">
              <Volume2 className="h-4 w-4 text-[#63584e]" />
              <input
                aria-label="Toll volume"
                type="range"
                min={0}
                max={100}
                value={tollVolume}
                onChange={(e) => setTollVolume(Number(e.target.value))}
                className="flex-1"
              />
              <span className="w-10 text-right text-xs font-medium tabular-nums text-[#3d342c]">
                {tollVolume}%
              </span>
            </div>
            <div className="sm:col-span-2">
              <button
                type="submit"
                className="inline-flex items-center gap-2 rounded-xl bg-[#7c2330] px-4 py-2 text-sm font-semibold text-[#fdfbf6] hover:bg-[#621a24]"
              >
                <Bell className="h-4 w-4" />
                Ring {tollCount}× Now
              </button>
            </div>
          </form>
        </section>

        <section className="rounded-2xl border border-[#dcd2c0] bg-[#fdfbf6] p-5 shadow-xs">
          <h2 className="font-serif text-xl font-semibold text-[#231d19]">
            Play Audio, MIDI, or Playlist
          </h2>
          <p className="mb-4 text-xs text-[#63584e]">
            Select any track or playlist from your library to play immediately on the tower.
          </p>
          <div className="space-y-3">
            <div>
              <label htmlFor="single-target" className="mb-1 block text-xs font-medium text-[#63584e]">
                Track or Playlist
              </label>
              <div className="flex items-center gap-2">
                <select
                  id="single-target"
                  value={singleTarget}
                  onChange={(e) => setSingleTarget(e.target.value)}
                  className="min-w-0 flex-1 rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm text-[#231d19]"
                >
                  {playlists.length > 0 && (
                    <optgroup label="Curated Playlists">
                      {playlists.map((p) => (
                        <option key={`playlist:${p.id}`} value={`playlist:${p.id}`}>
                          {p.name} ({p.items.length} tracks)
                        </option>
                      ))}
                    </optgroup>
                  )}
                  <optgroup label="Individual Hymns & Bells">
                    {playableMedia.map((m) => (
                      <option key={`media:${m.id}`} value={`media:${m.id}`}>
                        {m.name} ({m.category} · {m.duration_sec}s)
                      </option>
                    ))}
                  </optgroup>
                </select>
                <PreviewButton
                  active={Boolean(singleTarget && previewKey === singleTarget)}
                  disabled={!singleTarget}
                  onClick={() => {
                    const val = singleTarget || (playableMedia[0] ? `media:${playableMedia[0].id}` : "");
                    if (!val) return;
                    const [kind, rawId] = val.split(":");
                    if (kind === "playlist") {
                      const pl = playlists.find((p) => p.id === Number(rawId));
                      if (pl) onPreviewPlaylist(pl);
                    } else {
                      const m = playableMedia.find((item) => item.id === Number(rawId));
                      if (m) onPreviewMedia(m);
                    }
                  }}
                />
              </div>
            </div>
            <button
              type="button"
              onClick={triggerSingle}
              className="inline-flex items-center gap-2 rounded-xl bg-[#7c2330] px-4 py-2 text-sm font-semibold text-[#fdfbf6] hover:bg-[#621a24]"
            >
              <Play className="h-4 w-4 fill-current" />
              Play on Tower
            </button>
          </div>
        </section>
      </div>

      {/* Recent Activity */}
      <section className="rounded-2xl border border-[#dcd2c0] bg-[#fdfbf6] p-5 shadow-xs">
        <h2 className="mb-3 font-serif text-xl font-semibold text-[#231d19]">Recent Tower Activity</h2>
        {status.recent_logs.length === 0 ? (
          <p className="text-sm text-[#63584e]">No activity recorded yet.</p>
        ) : (
          <div className="divide-y divide-[#ebe3d4]">
            {status.recent_logs.slice(0, 8).map((log, i) => (
              <div key={log.id ?? i} className="flex items-center justify-between gap-4 py-2.5 text-sm">
                <div className="min-w-0">
                  <p className="truncate font-medium text-[#231d19]">{log.title}</p>
                  <p className="text-xs text-[#63584e]">
                    {new Date(log.timestamp).toLocaleString()} · {log.source}
                    {log.detail ? ` — ${log.detail}` : ""}
                  </p>
                </div>
                <span
                  className={`shrink-0 rounded-full px-2.5 py-0.5 text-xs font-medium ${
                    log.status === "played" || log.status === "connected"
                      ? "bg-[#e8f2ec] text-[#2d5a42]"
                      : log.status === "skipped" || log.status === "muted"
                        ? "bg-[#f3ead6] text-[#6f4f16]"
                        : "bg-[#faeaea] text-[#9b2226]"
                  }`}
                >
                  {log.status}
                </span>
              </div>
            ))}
          </div>
        )}
      </section>

      <ModalDialog open={qrOpen} title="Add Quick Ring Button" onClose={() => setQrOpen(false)}>
        <form onSubmit={createQuickRing} className="space-y-4">
          <div>
            <label htmlFor="qr-name" className="mb-1 block text-xs font-medium text-[#3d342c]">
              Button Label
            </label>
            <input
              id="qr-name"
              required
              autoFocus
              value={qrName}
              onChange={(e) => setQrName(e.target.value)}
              placeholder="Sunday Peal"
              className="w-full rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm text-[#231d19]"
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label htmlFor="qr-type" className="mb-1 block text-xs font-medium text-[#3d342c]">
                Action Type
              </label>
              <select
                id="qr-type"
                value={qrType}
                onChange={(e) => {
                  const next = e.target.value as "media" | "playlist" | "toll";
                  setQrType(next);
                  if (next === "playlist" && playlists[0]) setQrTargetId(playlists[0].id);
                  else if (playableMedia[0]) setQrTargetId(playableMedia[0].id);
                }}
                className="w-full rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm text-[#231d19]"
              >
                <option value="media">Single Audio/MIDI</option>
                <option value="toll">Toll N Times</option>
                {playlists.length > 0 && <option value="playlist">Playlist</option>}
              </select>
            </div>
            <div>
              <label htmlFor="qr-vol" className="mb-1 block text-xs font-medium text-[#3d342c]">
                Volume (%)
              </label>
              <input
                id="qr-vol"
                type="number"
                min={0}
                max={100}
                value={qrVol}
                onChange={(e) => setQrVol(Number(e.target.value))}
                className="w-full rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm text-[#231d19]"
              />
            </div>
          </div>

          <div>
            <label htmlFor="qr-target" className="mb-1 block text-xs font-medium text-[#3d342c]">
              Target
            </label>
            <div className="flex items-center gap-2">
              <select
                id="qr-target"
                value={qrTargetId}
                onChange={(e) => setQrTargetId(Number(e.target.value))}
                className="min-w-0 flex-1 rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm text-[#231d19]"
              >
                {qrType === "playlist"
                  ? playlists.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}
                      </option>
                    ))
                  : playableMedia.map((m) => (
                      <option key={m.id} value={m.id}>
                        {m.name}
                      </option>
                    ))}
              </select>
              <PreviewButton
                compact
                active={
                  qrType === "playlist"
                    ? previewKey === `playlist:${qrTargetId}`
                    : previewKey === `media:${qrTargetId}`
                }
                onClick={() => {
                  if (qrType === "playlist") {
                    const pl = playlists.find((p) => p.id === Number(qrTargetId));
                    if (pl) onPreviewPlaylist(pl);
                  } else {
                    const m = playableMedia.find((item) => item.id === Number(qrTargetId));
                    if (m) onPreviewMedia(m);
                  }
                }}
              />
            </div>
          </div>

          {qrType === "toll" && (
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label htmlFor="qr-count" className="mb-1 block text-xs font-medium text-[#3d342c]">
                  Count
                </label>
                <input
                  id="qr-count"
                  type="number"
                  min={1}
                  max={100}
                  value={qrCount}
                  onChange={(e) => setQrCount(Number(e.target.value))}
                  className="w-full rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm text-[#231d19]"
                />
              </div>
              <div>
                <label htmlFor="qr-int" className="mb-1 block text-xs font-medium text-[#3d342c]">
                  Interval (sec)
                </label>
                <input
                  id="qr-int"
                  type="number"
                  min={0.5}
                  max={60}
                  step={0.5}
                  value={qrInterval}
                  onChange={(e) => setQrInterval(Number(e.target.value))}
                  className="w-full rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm text-[#231d19]"
                />
              </div>
            </div>
          )}

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setQrOpen(false)}
              className="rounded-xl border border-[#d2c6b2] px-4 py-2 text-sm text-[#63584e] hover:bg-[#efe8da]"
            >
              Cancel
            </button>
            <button
              type="submit"
              className="rounded-xl bg-[#7c2330] px-4 py-2 text-sm font-semibold text-[#fdfbf6] hover:bg-[#621a24]"
            >
              Save Button
            </button>
          </div>
        </form>
      </ModalDialog>
    </div>
  );
}
