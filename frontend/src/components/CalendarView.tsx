import { useEffect, useState } from "react";
import { Calendar as CalendarIcon, Plus, Trash2, VolumeX } from "lucide-react";
import { apiFetch } from "../api";
import type {
  CalendarOverride,
  LiturgicalProfile,
  MediaItem,
  MuteWindow,
  Playlist,
} from "../types";
import { ModalDialog } from "./ModalDialog";
import { PreviewButton } from "./PreviewButton";

interface CalendarViewProps {
  media: MediaItem[];
  playlists: Playlist[];
  profiles: LiturgicalProfile[];
  previewKey: string | null;
  onPreviewMedia: (item: MediaItem) => void;
  onPreviewPlaylist: (playlist: Playlist) => void;
  onRefreshGlobal: () => void;
  onNotify: (msg: string, isError?: boolean) => void;
}

interface FeastItem {
  name: string;
  date: string;
  season: string;
  color?: string;
}

interface TraditionOption {
  slug: string;
  name: string;
  description: string;
}

const COLOR_DOT: Record<string, string> = {
  purple: "#5b3a70",
  white: "#b38b37",
  green: "#2b5b42",
  red: "#8b1e2b",
  black: "#2a2623",
};

export function CalendarView({
  media,
  playlists,
  profiles,
  previewKey,
  onPreviewMedia,
  onPreviewPlaylist,
  onRefreshGlobal,
  onNotify,
}: CalendarViewProps) {
  const playableMedia = media.filter((m) => m.kind !== "soundfont");
  const [year, setYear] = useState(new Date().getFullYear());
  const [tradition, setTradition] = useState("episcopal");
  const [traditions, setTraditions] = useState<TraditionOption[]>([]);
  const [feasts, setFeasts] = useState<FeastItem[]>([]);
  const [todaySeason, setTodaySeason] = useState("");
  const [overrides, setOverrides] = useState<CalendarOverride[]>([]);
  const [mutes, setMutes] = useState<MuteWindow[]>([]);

  // Override modal
  const [ovOpen, setOvOpen] = useState(false);
  const [ovName, setOvName] = useState("");
  const [ovDate, setOvDate] = useState(new Date().toISOString().slice(0, 10));
  const [ovAnnual, setOvAnnual] = useState(false);
  const [ovType, setOvType] = useState<"profile" | "event" | "mute">("event");
  const [ovProfile, setOvProfile] = useState("christmas");
  const [ovTime, setOvTime] = useState("12:00");
  const [ovTargetType, setOvTargetType] = useState<"media" | "playlist">("media");
  const [ovTargetId, setOvTargetId] = useState<number>(playableMedia[0]?.id ?? 1);
  const [ovVol, setOvVol] = useState(85);

  // Mute window modal
  const [mwOpen, setMwOpen] = useState(false);
  const [mwName, setMwName] = useState("");
  const [mwRecurring, setMwRecurring] = useState(true);
  const [mwDays, setMwDays] = useState("0,1,2,3,4,5,6");
  const [mwStartTime, setMwStartTime] = useState("22:00");
  const [mwEndTime, setMwEndTime] = useState("07:00");
  const [mwStartDt, setMwStartDt] = useState("");
  const [mwEndDt, setMwEndDt] = useState("");

  async function load(tradOverride?: string) {
    const q = tradOverride ? `?tradition=${encodeURIComponent(tradOverride)}` : "";
    const [lit, ovs, mws] = await Promise.all([
      apiFetch<{
        year: number;
        tradition: string;
        traditions: TraditionOption[];
        today_season: string;
        feasts: FeastItem[];
      }>(`/api/calendar/liturgical/${year}${q}`),
      apiFetch<CalendarOverride[]>("/api/calendar/overrides"),
      apiFetch<MuteWindow[]>("/api/calendar/mutes"),
    ]);
    setTradition(lit.tradition);
    setTraditions(lit.traditions);
    setFeasts(lit.feasts);
    setTodaySeason(lit.today_season);
    setOverrides(ovs);
    setMutes(mws);
  }

  useEffect(() => {
    void load();
  }, [year]);

  async function changeTradition(nextTrad: string) {
    setTradition(nextTrad);
    try {
      await apiFetch("/api/settings", {
        method: "PUT",
        body: JSON.stringify({ liturgical_tradition: nextTrad }),
      });
      await load(nextTrad);
      onRefreshGlobal();
      onNotify("Liturgical tradition updated");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Failed to update tradition", true);
    }
  }

  async function toggleProfileSilent(p: LiturgicalProfile) {
    await apiFetch(`/api/calendar/profiles/${p.id}`, {
      method: "PUT",
      body: JSON.stringify({
        slug: p.slug,
        name: p.name,
        description: p.description,
        is_silent: !p.is_silent,
        default_volume: p.default_volume,
      }),
    });
    onRefreshGlobal();
    onNotify(`Updated profile ${p.name}`);
  }

  async function saveOverride(e: React.FormEvent) {
    e.preventDefault();
    const dateVal = ovAnnual && ovDate.length === 10 ? ovDate.slice(5) : ovDate;
    try {
      await apiFetch("/api/calendar/overrides", {
        method: "POST",
        body: JSON.stringify({
          name: ovName,
          date_mmdd_or_iso: dateVal,
          is_annual: ovAnnual,
          override_type: ovType,
          profile_slug: ovType === "profile" ? ovProfile : null,
          time_hhmm: ovType === "event" ? ovTime : null,
          target_type: ovType === "event" ? ovTargetType : null,
          target_id: ovType === "event" ? Number(ovTargetId) : null,
          volume: ovVol,
        }),
      });
      setOvOpen(false);
      setOvName("");
      await load();
      onNotify("Calendar override added");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Failed to save override", true);
    }
  }

  async function saveMute(e: React.FormEvent) {
    e.preventDefault();
    try {
      await apiFetch("/api/calendar/mutes", {
        method: "POST",
        body: JSON.stringify({
          name: mwName,
          enabled: true,
          is_recurring: mwRecurring,
          days_of_week: mwDays,
          start_time: mwRecurring ? mwStartTime : null,
          end_time: mwRecurring ? mwEndTime : null,
          start_datetime: !mwRecurring ? mwStartDt : null,
          end_datetime: !mwRecurring ? mwEndDt : null,
        }),
      });
      setMwOpen(false);
      setMwName("");
      await load();
      onNotify("Mute window created");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Failed to create mute window", true);
    }
  }

  return (
    <div className="space-y-6">
      {/* Liturgical Seasons & Computus */}
      <div className="grid gap-4 lg:grid-cols-2">
        <section className="rounded-2xl border border-[#dcd2c0] bg-[#fdfbf6] p-5 shadow-xs">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <CalendarIcon className="h-5 w-5 text-[#8c6723]" />
              <div>
                <h2 className="font-serif text-xl font-semibold text-[#231d19]">
                  Liturgical Calendar
                </h2>
                <p className="text-xs text-[#63584e]">
                  Today&apos;s computed season:{" "}
                  <span className="font-semibold text-[#7c2330]">{todaySeason}</span>
                </p>
              </div>
            </div>
            <div className="flex items-center gap-2">
              <select
                aria-label="Church liturgical tradition"
                value={tradition}
                onChange={(e) => void changeTradition(e.target.value)}
                className="rounded-xl border border-[#d2c6b2] bg-white px-2.5 py-1.5 text-xs font-medium text-[#231d19]"
              >
                {traditions.map((t) => (
                  <option key={t.slug} value={t.slug}>
                    {t.name}
                  </option>
                ))}
              </select>
              <input
                aria-label="Liturgical year"
                type="number"
                min={2000}
                max={2150}
                value={year}
                onChange={(e) => setYear(Number(e.target.value))}
                className="w-20 rounded-xl border border-[#d2c6b2] bg-white px-2.5 py-1.5 text-xs"
              />
            </div>
          </div>
          <div className="divide-y divide-[#ebe3d4] text-sm">
            {feasts.map((f) => (
              <div key={f.name} className="flex items-center justify-between py-2">
                <span className="flex items-center gap-2 font-serif text-base text-[#231d19]">
                  <span
                    className="h-2 w-2 rounded-full"
                    style={{ backgroundColor: COLOR_DOT[f.color || "green"] || "#2b5b42" }}
                  />
                  {f.name}
                </span>
                <div className="flex items-center gap-3">
                  <span className="rounded-md bg-[#efe8da] px-2 py-0.5 text-xs font-medium text-[#63584e]">
                    {f.season}
                  </span>
                  <span className="font-mono text-xs tabular-nums text-[#63584e]">{f.date}</span>
                </div>
              </div>
            ))}
          </div>
        </section>

        <section className="rounded-2xl border border-[#dcd2c0] bg-[#fdfbf6] p-5 shadow-xs">
          <h2 className="font-serif text-xl font-semibold text-[#231d19]">Season Profiles</h2>
          <p className="mb-4 text-xs text-[#63584e]">
            Schedules can target specific liturgical seasons; silent profiles suppress all automatic bells.
          </p>
          <div className="space-y-2.5">
            {profiles.map((p) => (
              <div
                key={p.id}
                className="flex items-center justify-between rounded-xl border border-[#e2d8c7] bg-[#f6f1e7]/60 p-3"
              >
                <div>
                  <p className="font-serif text-base font-medium text-[#231d19]">
                    {p.name}{" "}
                    <span className="ml-1 font-mono text-xs text-[#8a7c6d]">({p.slug})</span>
                  </p>
                  <p className="text-xs text-[#63584e]">{p.description}</p>
                </div>
                <button
                  type="button"
                  onClick={() => toggleProfileSilent(p)}
                  className={`rounded-lg px-3 py-1 text-xs font-semibold ${
                    p.is_silent
                      ? "border border-[#9b2226]/30 bg-[#faeaea] text-[#9b2226]"
                      : "bg-[#e8f2ec] text-[#2d5a42]"
                  }`}
                >
                  {p.is_silent ? "Silent" : "Active"}
                </button>
              </div>
            ))}
          </div>
        </section>
      </div>

      {/* Special Date Overrides */}
      <section className="rounded-2xl border border-[#dcd2c0] bg-[#fdfbf6] p-5 shadow-xs">
        <div className="mb-4 flex items-center justify-between">
          <div>
            <h2 className="font-serif text-xl font-semibold text-[#231d19]">
              Holiday &amp; Special Date Overrides
            </h2>
            <p className="text-xs text-[#63584e]">
              Schedule special concerts, swap seasonal profiles, or silence bells for an entire day.
            </p>
          </div>
          <button
            type="button"
            onClick={() => {
              setOvTargetId(playableMedia[0]?.id ?? 1);
              setOvOpen(true);
            }}
            className="inline-flex items-center gap-1.5 rounded-xl bg-[#7c2330] px-3.5 py-2 text-sm font-semibold text-[#fdfbf6] hover:bg-[#621a24]"
          >
            <Plus className="h-4 w-4" />
            Add Override
          </button>
        </div>

        {overrides.length === 0 ? (
          <p className="text-sm text-[#63584e]">No special date overrides configured.</p>
        ) : (
          <div className="divide-y divide-[#ebe3d4] text-sm">
            {overrides.map((ov) => (
              <div key={ov.id} className="flex items-center justify-between py-2.5">
                <div>
                  <p className="font-serif text-base font-medium text-[#231d19]">{ov.name}</p>
                  <p className="text-xs text-[#63584e]">
                    {ov.is_annual ? `Annual (${ov.date_mmdd_or_iso})` : ov.date_mmdd_or_iso} · Type:{" "}
                    {ov.override_type}
                    {ov.time_hhmm ? ` at ${ov.time_hhmm}` : ""}
                    {ov.profile_slug ? ` → ${ov.profile_slug}` : ""}
                  </p>
                </div>
                <button
                  type="button"
                  onClick={async () => {
                    await apiFetch(`/api/calendar/overrides/${ov.id}`, { method: "DELETE" });
                    await load();
                  }}
                  aria-label={`Delete ${ov.name}`}
                  className="rounded-lg p-1.5 text-[#63584e] hover:bg-[#faeaea] hover:text-[#9b2226]"
                >
                  <Trash2 className="h-4 w-4" />
                </button>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Mute Windows */}
      <section className="rounded-2xl border border-[#dcd2c0] bg-[#fdfbf6] p-5 shadow-xs">
        <div className="mb-4 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <VolumeX className="h-5 w-5 text-[#8c6723]" />
            <div>
              <h2 className="font-serif text-xl font-semibold text-[#231d19]">
                Mute / Blackout Windows
              </h2>
              <p className="text-xs text-[#63584e]">
                Quiet hours or temporary blackout spans during services and ceremonies
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={() => setMwOpen(true)}
            className="inline-flex items-center gap-1.5 rounded-xl border border-[#d2c6b2] bg-[#f6f1e7] px-3.5 py-2 text-sm font-medium text-[#231d19] hover:bg-[#efe8da]"
          >
            <Plus className="h-4 w-4" />
            Add Mute Window
          </button>
        </div>

        {mutes.length === 0 ? (
          <p className="text-sm text-[#63584e]">No mute windows configured.</p>
        ) : (
          <div className="divide-y divide-[#ebe3d4] text-sm">
            {mutes.map((m) => (
              <div key={m.id} className="flex items-center justify-between py-2.5">
                <div>
                  <p className="font-serif text-base font-medium text-[#231d19]">{m.name}</p>
                  <p className="text-xs text-[#63584e]">
                    {m.is_recurring
                      ? `Recurring ${m.start_time}–${m.end_time}`
                      : `${m.start_datetime} → ${m.end_datetime}`}
                  </p>
                </div>
                <button
                  type="button"
                  onClick={async () => {
                    await apiFetch(`/api/calendar/mutes/${m.id}`, { method: "DELETE" });
                    await load();
                  }}
                  aria-label={`Delete ${m.name}`}
                  className="rounded-lg p-1.5 text-[#63584e] hover:bg-[#faeaea] hover:text-[#9b2226]"
                >
                  <Trash2 className="h-4 w-4" />
                </button>
              </div>
            ))}
          </div>
        )}
      </section>

      <ModalDialog open={ovOpen} title="Add Calendar Override" onClose={() => setOvOpen(false)}>
        <form onSubmit={saveOverride} className="space-y-4">
          <div>
            <label htmlFor="ov-name" className="mb-1 block text-xs font-medium text-[#3d342c]">
              Override Name
            </label>
            <input
              id="ov-name"
              required
              autoFocus
              value={ovName}
              onChange={(e) => setOvName(e.target.value)}
              placeholder="Christmas Midnight Peal"
              className="w-full rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm"
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label htmlFor="ov-date" className="mb-1 block text-xs font-medium text-[#3d342c]">
                Date
              </label>
              <input
                id="ov-date"
                type="date"
                required
                value={ovDate}
                onChange={(e) => setOvDate(e.target.value)}
                className="w-full rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label htmlFor="ov-type" className="mb-1 block text-xs font-medium text-[#3d342c]">
                Override Type
              </label>
              <select
                id="ov-type"
                value={ovType}
                onChange={(e) => setOvType(e.target.value as "profile" | "event" | "mute")}
                className="w-full rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm"
              >
                <option value="event">Special Chime Event</option>
                <option value="profile">Swap Season Profile</option>
                <option value="mute">Silence Entire Day</option>
              </select>
            </div>
          </div>

          <label className="inline-flex items-center gap-2 text-sm text-[#231d19]">
            <input type="checkbox" checked={ovAnnual} onChange={(e) => setOvAnnual(e.target.checked)} />
            Repeat annually on this month &amp; day
          </label>

          {ovType === "profile" && (
            <div>
              <label htmlFor="ov-prof" className="mb-1 block text-xs font-medium text-[#3d342c]">
                Profile
              </label>
              <select
                id="ov-prof"
                value={ovProfile}
                onChange={(e) => setOvProfile(e.target.value)}
                className="w-full rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm"
              >
                {profiles.map((p) => (
                  <option key={p.slug} value={p.slug}>
                    {p.name}
                  </option>
                ))}
              </select>
            </div>
          )}

          {ovType === "event" && (
            <>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label htmlFor="ov-time" className="mb-1 block text-xs font-medium text-[#3d342c]">
                    Time
                  </label>
                  <input
                    id="ov-time"
                    type="time"
                    value={ovTime}
                    onChange={(e) => setOvTime(e.target.value)}
                    className="w-full rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm"
                  />
                </div>
                <div>
                  <label htmlFor="ov-vol" className="mb-1 block text-xs font-medium text-[#3d342c]">
                    Volume (%)
                  </label>
                  <input
                    id="ov-vol"
                    type="number"
                    min={0}
                    max={100}
                    value={ovVol}
                    onChange={(e) => setOvVol(Number(e.target.value))}
                    className="w-full rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm"
                  />
                </div>
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label htmlFor="ov-tt" className="mb-1 block text-xs font-medium text-[#3d342c]">
                    Target Type
                  </label>
                  <select
                    id="ov-tt"
                    value={ovTargetType}
                    onChange={(e) => {
                      const next = e.target.value as "media" | "playlist";
                      setOvTargetType(next);
                      if (next === "playlist" && playlists[0]) setOvTargetId(playlists[0].id);
                      else if (playableMedia[0]) setOvTargetId(playableMedia[0].id);
                    }}
                    className="w-full rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm"
                  >
                    <option value="media">Audio / MIDI</option>
                    {playlists.length > 0 && <option value="playlist">Playlist</option>}
                  </select>
                </div>
                <div>
                  <label htmlFor="ov-tid" className="mb-1 block text-xs font-medium text-[#3d342c]">
                    Selection
                  </label>
                  <div className="flex items-center gap-2">
                    <select
                      id="ov-tid"
                      value={ovTargetId}
                      onChange={(e) => setOvTargetId(Number(e.target.value))}
                      className="min-w-0 flex-1 rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm"
                    >
                      {ovTargetType === "playlist"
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
                        ovTargetType === "playlist"
                          ? previewKey === `playlist:${ovTargetId}`
                          : previewKey === `media:${ovTargetId}`
                      }
                      onClick={() => {
                        if (ovTargetType === "playlist") {
                          const pl = playlists.find((p) => p.id === Number(ovTargetId));
                          if (pl) onPreviewPlaylist(pl);
                        } else {
                          const m = playableMedia.find((item) => item.id === Number(ovTargetId));
                          if (m) onPreviewMedia(m);
                        }
                      }}
                    />
                  </div>
                </div>
              </div>
            </>
          )}

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setOvOpen(false)}
              className="rounded-xl border border-[#d2c6b2] px-4 py-2 text-sm text-[#63584e] hover:bg-[#efe8da]"
            >
              Cancel
            </button>
            <button
              type="submit"
              className="rounded-xl bg-[#7c2330] px-4 py-2 text-sm font-semibold text-[#fdfbf6] hover:bg-[#621a24]"
            >
              Save Override
            </button>
          </div>
        </form>
      </ModalDialog>

      <ModalDialog open={mwOpen} title="Add Mute Window" onClose={() => setMwOpen(false)}>
        <form onSubmit={saveMute} className="space-y-4">
          <div>
            <label htmlFor="mw-name" className="mb-1 block text-xs font-medium text-[#3d342c]">
              Window Name
            </label>
            <input
              id="mw-name"
              required
              autoFocus
              value={mwName}
              onChange={(e) => setMwName(e.target.value)}
              placeholder="Sunday Service Quiet Time"
              className="w-full rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm"
            />
          </div>
          <label className="inline-flex items-center gap-2 text-sm text-[#231d19]">
            <input
              type="checkbox"
              checked={mwRecurring}
              onChange={(e) => setMwRecurring(e.target.checked)}
            />
            Recurring daily / weekly window
          </label>
          {mwRecurring ? (
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label htmlFor="mw-st" className="mb-1 block text-xs font-medium text-[#3d342c]">
                  Start Time
                </label>
                <input
                  id="mw-st"
                  type="time"
                  value={mwStartTime}
                  onChange={(e) => setMwStartTime(e.target.value)}
                  className="w-full rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label htmlFor="mw-et" className="mb-1 block text-xs font-medium text-[#3d342c]">
                  End Time
                </label>
                <input
                  id="mw-et"
                  type="time"
                  value={mwEndTime}
                  onChange={(e) => setMwEndTime(e.target.value)}
                  className="w-full rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm"
                />
              </div>
              <div className="col-span-2">
                <label htmlFor="mw-days" className="mb-1 block text-xs font-medium text-[#3d342c]">
                  Weekdays (0=Mon .. 6=Sun, comma-separated)
                </label>
                <input
                  id="mw-days"
                  value={mwDays}
                  onChange={(e) => setMwDays(e.target.value)}
                  className="w-full rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm"
                />
              </div>
            </div>
          ) : (
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label htmlFor="mw-sdt" className="mb-1 block text-xs font-medium text-[#3d342c]">
                  Start Date/Time
                </label>
                <input
                  id="mw-sdt"
                  type="datetime-local"
                  required
                  value={mwStartDt}
                  onChange={(e) => setMwStartDt(e.target.value)}
                  className="w-full rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label htmlFor="mw-edt" className="mb-1 block text-xs font-medium text-[#3d342c]">
                  End Date/Time
                </label>
                <input
                  id="mw-edt"
                  type="datetime-local"
                  required
                  value={mwEndDt}
                  onChange={(e) => setMwEndDt(e.target.value)}
                  className="w-full rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm"
                />
              </div>
            </div>
          )}
          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setMwOpen(false)}
              className="rounded-xl border border-[#d2c6b2] px-4 py-2 text-sm text-[#63584e] hover:bg-[#efe8da]"
            >
              Cancel
            </button>
            <button
              type="submit"
              className="rounded-xl bg-[#7c2330] px-4 py-2 text-sm font-semibold text-[#fdfbf6] hover:bg-[#621a24]"
            >
              Save Mute Window
            </button>
          </div>
        </form>
      </ModalDialog>
    </div>
  );
}
