import { useCallback, useEffect, useState } from "react";
import {
  Bell,
  Calendar,
  Clock,
  LogOut,
  Music,
  Sliders,
  Square,
  UserCheck,
  Volume2,
  VolumeX,
} from "lucide-react";
import { apiFetch } from "./api";
import { AccountLogsView } from "./components/AccountLogsView";
import { AudioSettingsView } from "./components/AudioSettingsView";
import { AuthGate } from "./components/AuthGate";
import { CalendarView } from "./components/CalendarView";
import { DashboardView } from "./components/DashboardView";
import { LibraryView } from "./components/LibraryView";
import { PreviewBar } from "./components/PreviewBar";
import { SchedulesView } from "./components/SchedulesView";
import { TowerCrest } from "./components/TowerCrest";
import type {
  AuthStatus,
  DashboardStatus,
  LiturgicalProfile,
  MediaItem,
  Playlist,
  PreviewSession,
  QuickRing,
} from "./types";

type TabKey = "dashboard" | "schedules" | "calendar" | "library" | "audio" | "account";

const LITURGICAL_RIBBON: Record<string, string> = {
  purple: "#5b3a70",
  white: "#b38b37",
  green: "#2b5b42",
  red: "#8b1e2b",
  black: "#2a2623",
};

export default function App() {
  const [authStatus, setAuthStatus] = useState<AuthStatus | null>(null);
  const [tab, setTab] = useState<TabKey>("dashboard");
  const [status, setStatus] = useState<DashboardStatus | null>(null);
  const [media, setMedia] = useState<MediaItem[]>([]);
  const [playlists, setPlaylists] = useState<Playlist[]>([]);
  const [quickRings, setQuickRings] = useState<QuickRing[]>([]);
  const [profiles, setProfiles] = useState<LiturgicalProfile[]>([]);
  const [previewSession, setPreviewSession] = useState<PreviewSession | null>(null);
  const [toast, setToast] = useState<{ msg: string; isError: boolean } | null>(null);

  const notify = useCallback((msg: string, isError = false) => {
    setToast({ msg, isError });
    window.setTimeout(() => {
      setToast((cur) => (cur?.msg === msg ? null : cur));
    }, 4000);
  }, []);

  const previewMedia = useCallback((item: MediaItem) => {
    if (item.kind === "soundfont") return;
    const kind: "audio" | "midi" = item.kind;
    const key = `media:${item.id}`;
    setPreviewSession((cur) =>
      cur?.key === key
        ? null
        : {
            key,
            title: item.name,
            items: [
              {
                mediaId: item.id,
                name: item.name,
                kind,
                gapSec: 0,
              },
            ],
          }
    );
  }, []);

  const previewPlaylist = useCallback(
    (pl: Playlist) => {
      const key = `playlist:${pl.id}`;
      const trackItems = pl.items
        .map((it) => {
          const found = media.find((m) => m.id === it.media_id);
          const kind = (it.kind === "midi" || found?.kind === "midi" ? "midi" : "audio") as
            | "audio"
            | "midi";
          return {
            mediaId: it.media_id,
            name: it.media_name || found?.name || `Track #${it.media_id}`,
            kind,
            gapSec: Number(it.gap_sec || 0),
          };
        })
        .filter(Boolean);
      const leadIn = pl.lead_in_media_id
        ? media.find((m) => m.id === pl.lead_in_media_id)
        : undefined;
      const items = leadIn
        ? [
            {
              mediaId: leadIn.id,
              name: leadIn.name,
              kind: (leadIn.kind === "midi" ? "midi" : "audio") as "audio" | "midi",
              gapSec: Number(pl.lead_in_gap_sec ?? 2.0),
            },
            ...trackItems,
          ]
        : trackItems;
      if (items.length === 0) {
        notify("Playlist has no tracks to preview.", true);
        return;
      }
      setPreviewSession((cur) => (cur?.key === key ? null : { key, title: pl.name, items }));
    },
    [media, notify]
  );

  const loadAuth = useCallback(async () => {
    const res = await apiFetch<AuthStatus>("/api/auth/status");
    setAuthStatus(res);
    return res;
  }, []);

  const loadAll = useCallback(async () => {
    const [st, lib, pls, qrs, profs] = await Promise.all([
      apiFetch<DashboardStatus>("/api/status"),
      apiFetch<MediaItem[]>("/api/library"),
      apiFetch<Playlist[]>("/api/playlists"),
      apiFetch<QuickRing[]>("/api/quick-rings"),
      apiFetch<LiturgicalProfile[]>("/api/calendar/profiles"),
    ]);
    setStatus(st);
    setMedia(lib);
    setPlaylists(pls);
    setQuickRings(qrs);
    setProfiles(profs);
  }, []);

  useEffect(() => {
    void loadAuth();
  }, [loadAuth]);

  useEffect(() => {
    if (!authStatus?.authenticated) return;
    void loadAll();
    const timer = window.setInterval(() => {
      void apiFetch<DashboardStatus>("/api/status").then(setStatus).catch(() => {});
    }, 10000);

    const es = new EventSource("/api/events");
    es.addEventListener("playback", (e) => {
      try {
        const pb = JSON.parse((e as MessageEvent).data);
        setStatus((prev) => (prev ? { ...prev, playback: pb } : prev));
      } catch {
        // ignore parse error
      }
    });
    es.addEventListener("devices", () => {
      void apiFetch<DashboardStatus>("/api/status").then(setStatus).catch(() => {});
    });
    es.addEventListener("log", () => {
      void apiFetch<DashboardStatus>("/api/status").then(setStatus).catch(() => {});
    });
    es.addEventListener("status_refresh", () => {
      void apiFetch<DashboardStatus>("/api/status").then(setStatus).catch(() => {});
    });

    return () => {
      window.clearInterval(timer);
      es.close();
    };
  }, [authStatus?.authenticated, loadAll]);

  if (!authStatus) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#f6f1e7] font-serif text-lg text-[#63584e]">
        Loading Steeple Bell...
      </div>
    );
  }

  if (!authStatus.authenticated) {
    return (
      <AuthGate
        authStatus={authStatus}
        onAuthenticated={() => {
          void loadAuth();
        }}
      />
    );
  }

  const navItems: { key: TabKey; label: string; icon: typeof Bell }[] = [
    { key: "dashboard", label: "Dashboard", icon: Bell },
    { key: "schedules", label: "Schedules", icon: Clock },
    { key: "calendar", label: "Calendar & Mutes", icon: Calendar },
    { key: "library", label: "Library", icon: Music },
    { key: "audio", label: "FiiO DAC", icon: Sliders },
    { key: "account", label: "Account, Backup & Logs", icon: UserCheck },
  ];

  async function toggleMute(minutes?: number) {
    await apiFetch("/api/mute", {
      method: "POST",
      body: JSON.stringify(minutes ? { muted: true, minutes } : {}),
    });
    await loadAll();
  }

  async function updateVolume(vol: number) {
    setStatus((prev) => (prev ? { ...prev, master_volume: vol } : prev));
    await apiFetch("/api/volume", {
      method: "POST",
      body: JSON.stringify({ volume: vol }),
    });
  }

  async function handleLogout() {
    await apiFetch("/api/auth/logout", { method: "POST" });
    setStatus(null);
    await loadAuth();
  }

  const ribbonColor = LITURGICAL_RIBBON[status?.profile.color || "green"] || "#2b5b42";

  return (
    <div className="min-h-screen text-[#231d19]">
      {/* Liturgical Color Ribbon */}
      <div
        aria-hidden="true"
        className="h-[3px] w-full transition-colors duration-500"
        style={{ backgroundColor: ribbonColor }}
      />
      {/* Persistent Header */}
      <header className="sticky top-0 z-30 border-b border-[#dfd6c6] bg-[#fdfbf6]/95 pt-[env(safe-area-inset-top)] shadow-xs backdrop-blur">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-2.5 px-3 py-2.5 sm:gap-3 sm:px-4 sm:py-3">
          <div className="flex min-w-0 items-center gap-2.5 sm:gap-3">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-[#f6e8ea] text-[#7c2330] ring-1 ring-[#7c2330]/25 sm:h-10 sm:w-10">
              <TowerCrest className="h-5 w-5 sm:h-6 sm:w-6" />
            </div>
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-serif text-xl font-semibold tracking-tight text-[#231d19] sm:text-2xl">
                  Steeple Bell
                </span>
                {status && (
                  <span className="inline-flex items-center gap-1.5 rounded-md border border-[#d9c7a3] bg-[#f3ead6] px-2 py-0.5 text-xs font-medium text-[#6f4f16] sm:px-2.5">
                    <span
                      className="h-2 w-2 shrink-0 rounded-full"
                      style={{ backgroundColor: ribbonColor }}
                    />
                    <span className="truncate max-w-[14rem] sm:max-w-none">{status.profile.name}</span>
                  </span>
                )}
              </div>
              {status && (
                <p className="text-xs tabular-nums text-[#63584e]">
                  {status.profile.tradition_name ? `${status.profile.tradition_name} · ` : ""}
                  {new Date(status.server_time).toLocaleTimeString([], {
                    hour: "2-digit",
                    minute: "2-digit",
                  })}{" "}
                  ·{" "}
                  {status.fiio ? (
                    <span className="font-medium text-[#2d5a42]">FiiO: {status.fiio.card_name}</span>
                  ) : (
                    <span>Audio: {status.devices[0]?.card_name || "Default"}</span>
                  )}
                </p>
              )}
            </div>
          </div>

          {status && (
            <div className="flex flex-wrap items-center gap-2">
              <div className="flex items-center gap-2 rounded-xl border border-[#dcd2c0] bg-[#f6f1e7] px-3 py-1.5">
                <Volume2 className="h-4 w-4 text-[#63584e]" />
                <input
                  aria-label="Master volume"
                  type="range"
                  min={0}
                  max={100}
                  value={status.master_volume}
                  onChange={(e) => void updateVolume(Number(e.target.value))}
                  className="w-24"
                />
                <span className="w-8 text-right text-xs font-medium tabular-nums text-[#3d342c]">
                  {status.master_volume}%
                </span>
              </div>

              <button
                type="button"
                onClick={() => void toggleMute()}
                className={`inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-semibold transition ${
                  status.master_mute
                    ? "border border-[#9b2226]/30 bg-[#faeaea] text-[#7a1a1d]"
                    : "border border-[#dcd2c0] bg-[#fdfbf6] text-[#231d19] hover:bg-[#efe8da]"
                }`}
              >
                <VolumeX className="h-4 w-4" />
                {status.master_mute ? "Unmute" : "Mute"}
              </button>

              {!status.master_mute && (
                <button
                  type="button"
                  onClick={() => void toggleMute(60)}
                  className="rounded-xl border border-[#dcd2c0] bg-[#fdfbf6] px-2.5 py-1.5 text-xs font-medium text-[#63584e] hover:bg-[#efe8da] hover:text-[#231d19]"
                >
                  Mute 1h
                </button>
              )}

              <button
                type="button"
                onClick={async () => {
                  await apiFetch("/api/stop", { method: "POST" });
                  await loadAll();
                }}
                className={`inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-semibold transition ${
                  status.playback.playing
                    ? "bg-[#9b2226] text-white shadow-md hover:bg-[#7f1b1e]"
                    : "border border-[#dcd2c0] bg-[#fdfbf6] text-[#3d342c] hover:bg-[#efe8da]"
                }`}
              >
                <Square className="h-3.5 w-3.5 fill-current" />
                Stop
              </button>

              <button
                type="button"
                onClick={handleLogout}
                title="Sign out"
                aria-label="Sign out"
                className="rounded-xl border border-[#dcd2c0] p-1.5 text-[#63584e] hover:bg-[#efe8da] hover:text-[#231d19]"
              >
                <LogOut className="h-4 w-4" />
              </button>
            </div>
          )}
        </div>

        {/* Navigation Tabs */}
        <nav aria-label="Primary navigation" className="mx-auto flex max-w-7xl gap-1 overflow-x-auto px-3 pb-2.5 sm:px-4">
          {navItems.map((item) => {
            const Icon = item.icon;
            const active = tab === item.key;
            return (
              <button
                key={item.key}
                type="button"
                onClick={() => setTab(item.key)}
                className={`inline-flex shrink-0 items-center gap-2 rounded-xl px-3.5 py-2 text-sm font-medium transition ${
                  active
                    ? "border border-[#7c2330]/25 bg-[#f6e8ea] text-[#7c2330]"
                    : "text-[#63584e] hover:bg-[#efe8da] hover:text-[#231d19]"
                }`}
              >
                <Icon className="h-4 w-4" />
                {item.label}
              </button>
            );
          })}
        </nav>
      </header>

      <main className={`mx-auto max-w-7xl px-3 py-4 sm:px-4 sm:py-6 ${previewSession ? "pb-44 sm:pb-28" : ""}`}>
        {toast && (
          <div
            role="status"
            className={`mb-4 rounded-xl border px-4 py-2.5 text-sm ${
              toast.isError
                ? "border-[#9b2226]/30 bg-[#faeaea] text-[#7a1a1d]"
                : "border-[#2d5a42]/30 bg-[#e8f2ec] text-[#1f4430]"
            }`}
          >
            {toast.msg}
          </div>
        )}

        {!status ? (
          <p className="font-serif text-base text-[#63584e]">Loading tower status...</p>
        ) : (
          <>
            {tab === "dashboard" && (
              <DashboardView
                status={status}
                media={media}
                playlists={playlists}
                quickRings={quickRings}
                previewKey={previewSession?.key ?? null}
                onPreviewMedia={previewMedia}
                onPreviewPlaylist={previewPlaylist}
                onRefresh={() => void loadAll()}
                onNotify={notify}
              />
            )}
            {tab === "schedules" && (
              <SchedulesView
                media={media}
                playlists={playlists}
                profiles={profiles}
                previewKey={previewSession?.key ?? null}
                onPreviewMedia={previewMedia}
                onPreviewPlaylist={previewPlaylist}
                onNotify={notify}
              />
            )}
            {tab === "calendar" && (
              <CalendarView
                media={media}
                playlists={playlists}
                profiles={profiles}
                previewKey={previewSession?.key ?? null}
                onPreviewMedia={previewMedia}
                onPreviewPlaylist={previewPlaylist}
                onRefreshGlobal={() => void loadAll()}
                onNotify={notify}
              />
            )}
            {tab === "library" && (
              <LibraryView
                media={media}
                playlists={playlists}
                previewKey={previewSession?.key ?? null}
                onPreviewMedia={previewMedia}
                onPreviewPlaylist={previewPlaylist}
                onRefresh={() => void loadAll()}
                onNotify={notify}
              />
            )}
            {tab === "audio" && (
              <AudioSettingsView
                media={media}
                onRefreshGlobal={() => void loadAll()}
                onNotify={notify}
              />
            )}
            {tab === "account" && <AccountLogsView authStatus={authStatus} onNotify={notify} />}
          </>
        )}
      </main>

      {previewSession && (
        <PreviewBar session={previewSession} onClose={() => setPreviewSession(null)} />
      )}
    </div>
  );
}
