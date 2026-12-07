import { useEffect, useMemo, useState } from "react";
import { Check, ChevronDown, ChevronRight, Clock, Download, Edit2, Plus, Save, Search, Trash2 } from "lucide-react";
import { apiFetch } from "../api";
import type {
  ClockConfig,
  LiturgicalProfile,
  MediaItem,
  Playlist,
  PlaylistPlayMode,
  ScheduleItem,
  ScheduleSeasonTarget,
} from "../types";
import { ModalDialog } from "./ModalDialog";
import { PreviewButton } from "./PreviewButton";

const SEASON_DOT_COLORS: Record<string, string> = {
  advent: "#6b3fa0",
  christmas: "#c69214",
  epiphany: "#2f7d6d",
  lent: "#6b3fa0",
  easter: "#c69214",
  pentecost: "#9b2226",
  ordinary: "#2b5b42",
};

const PREFERRED_CATEGORY_ORDER = [
  "Service Bells",
  "Advent — Songs",
  "Advent — Scores",
  "Christmas — Songs",
  "Christmas — Scores",
  "Epiphany — Songs",
  "Epiphany — Scores",
  "Lent — Songs",
  "Lent — Short songs",
  "Lent — Scores",
  "Easter — Songs",
  "Easter — Short songs",
  "Easter — Scores",
  "Pentecost — Songs",
  "Pentecost — Short songs",
  "Pentecost — Scores",
  "Ordinary Time — Songs",
  "Ordinary Time — Short songs",
  "Ordinary Time — Scores",
  "Other hymns — Scores",
  "Organ preludes — not for the tower",
  "Liturgical",
  "Clock & Hour Tolls",
  "Quarter Chime",
  "Strike",
  "Utility Bells",
  "Other",
];

function formatDuration(sec: number): string {
  if (!sec || sec <= 0) return "0:00";
  const m = Math.floor(sec / 60);
  const s = Math.round(sec % 60);
  return `${m}:${String(s).padStart(2, "0")}`;
}

function playModeLabel(mode?: PlaylistPlayMode, playCount?: number): string {
  const k = Math.max(1, playCount ?? 1);
  switch (mode) {
    case "rotate_one":
      return `Rotate ${k}/trigger`;
    case "shuffle_one":
      return `Shuffle ${k}/trigger`;
    case "shuffle_all":
      return "Shuffle All";
    default:
      return "All in order";
  }
}

interface SchedulesViewProps {
  media: MediaItem[];
  playlists: Playlist[];
  profiles: LiturgicalProfile[];
  previewKey: string | null;
  onPreviewMedia: (item: MediaItem) => void;
  onPreviewPlaylist: (playlist: Playlist) => void;
  onNotify: (msg: string, isError?: boolean) => void;
}

const WEEKDAYS = [
  { idx: "0", label: "Mon" },
  { idx: "1", label: "Tue" },
  { idx: "2", label: "Wed" },
  { idx: "3", label: "Thu" },
  { idx: "4", label: "Fri" },
  { idx: "5", label: "Sat" },
  { idx: "6", label: "Sun" },
];

export function SchedulesView({
  media,
  playlists,
  profiles,
  previewKey,
  onPreviewMedia,
  onPreviewPlaylist,
  onNotify,
}: SchedulesViewProps) {
  const playableMedia = useMemo(() => media.filter((m) => m.kind !== "soundfont"), [media]);
  const groupedPlayableMedia = useMemo(() => {
    const groups = new Map<string, MediaItem[]>();
    for (const m of playableMedia) {
      const cat = m.category || "Other";
      const list = groups.get(cat) ?? [];
      list.push(m);
      groups.set(cat, list);
    }
    const keys = Array.from(groups.keys()).sort((a, b) => {
      const ia = PREFERRED_CATEGORY_ORDER.indexOf(a);
      const ib = PREFERRED_CATEGORY_ORDER.indexOf(b);
      if (ia !== -1 && ib !== -1) return ia - ib;
      if (ia !== -1) return -1;
      if (ib !== -1) return 1;
      return a.localeCompare(b);
    });
    return keys.map((cat) => ({ category: cat, items: groups.get(cat)! }));
  }, [playableMedia]);

  const [clock, setClock] = useState<ClockConfig | null>(null);
  const [schedules, setSchedules] = useState<ScheduleItem[]>([]);
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<ScheduleItem | null>(null);

  const [name, setName] = useState("");
  const [enabled, setEnabled] = useState(true);
  const [days, setDays] = useState<string[]>(["0", "1", "2", "3", "4", "5", "6"]);
  const [timeHhmm, setTimeHhmm] = useState("12:00");
  const [targetType, setTargetType] = useState<"media" | "playlist">("media");
  const [targetId, setTargetId] = useState<number>(playableMedia[0]?.id ?? 1);
  const [profileSlug, setProfileSlug] = useState("all");
  const [volume, setVolume] = useState(80);
  const [priority, setPriority] = useState(60);
  const [bySeason, setBySeason] = useState(false);
  const [seasonMap, setSeasonMap] = useState<Record<string, ScheduleSeasonTarget>>({});
  const [expandedScheduleId, setExpandedScheduleId] = useState<number | null>(null);
  const [pickerSearch, setPickerSearch] = useState("");
  const [pickerCategory, setPickerCategory] = useState("All");

  const activeSeasons = useMemo(() => profiles.filter((p) => !p.is_silent), [profiles]);

  const filteredPickerMedia = useMemo(() => {
    const q = pickerSearch.trim().toLowerCase();
    return playableMedia.filter((m) => {
      if (pickerCategory !== "All" && (m.category || "Other") !== pickerCategory) return false;
      if (!q) return true;
      return (
        m.name.toLowerCase().includes(q) ||
        (m.category || "").toLowerCase().includes(q) ||
        m.filename.toLowerCase().includes(q)
      );
    });
  }, [playableMedia, pickerCategory, pickerSearch]);

  const filteredPickerPlaylists = useMemo(() => {
    const q = pickerSearch.trim().toLowerCase();
    if (!q) return playlists;
    return playlists.filter(
      (p) => p.name.toLowerCase().includes(q) || p.description.toLowerCase().includes(q)
    );
  }, [playlists, pickerSearch]);

  async function load() {
    const [c, s] = await Promise.all([
      apiFetch<ClockConfig>("/api/clock"),
      apiFetch<ScheduleItem[]>("/api/schedules"),
    ]);
    setClock(c);
    setSchedules(s);
  }

  useEffect(() => {
    void load();
  }, []);

  async function saveClock(e: React.FormEvent) {
    e.preventDefault();
    if (!clock) return;
    try {
      const updated = await apiFetch<ClockConfig>("/api/clock", {
        method: "PUT",
        body: JSON.stringify(clock),
      });
      setClock(updated);
      onNotify("Clock chime configuration saved");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Failed to save clock config", true);
    }
  }

  function buildInitialSeasonMap(
    existingTargets?: ScheduleSeasonTarget[],
    fallbackType: "media" | "playlist" = playlists.length > 0 ? "playlist" : "media",
    fallbackId: number = (playlists[0]?.id ?? playableMedia[0]?.id ?? 1),
    fallbackVol: number = 80
  ): Record<string, ScheduleSeasonTarget> {
    const map: Record<string, ScheduleSeasonTarget> = {};
    const bySlug = new Map((existingTargets ?? []).map((t) => [t.profile_slug, t]));
    for (const prof of activeSeasons) {
      const existing = bySlug.get(prof.slug);
      if (existing) {
        map[prof.slug] = { ...existing };
      } else {
        const matchedPl = playlists.find((p) => {
          const low = p.name.toLowerCase();
          if (prof.slug === "ordinary") return low.includes("ordinary") || low.includes("after pentecost");
          if (prof.slug === "pentecost") return low.startsWith("pentecost");
          return low.includes(prof.slug);
        });
        map[prof.slug] = {
          profile_slug: prof.slug,
          target_type: matchedPl ? "playlist" : fallbackType,
          target_id: matchedPl ? matchedPl.id : fallbackId,
          volume: prof.default_volume ?? fallbackVol,
        };
      }
    }
    return map;
  }

  function openNew() {
    setEditing(null);
    setName("");
    setEnabled(true);
    setDays(["0", "1", "2", "3", "4", "5", "6"]);
    setTimeHhmm("12:00");
    setTargetType("media");
    setTargetId(playableMedia[0]?.id ?? 1);
    setProfileSlug("all");
    setVolume(80);
    setPriority(60);
    setBySeason(false);
    setSeasonMap(buildInitialSeasonMap());
    setPickerSearch("");
    setPickerCategory("All");
    setModalOpen(true);
  }

  function openEdit(item: ScheduleItem) {
    setEditing(item);
    setName(item.name);
    setEnabled(item.enabled);
    setDays(item.days_of_week.split(",").filter(Boolean));
    setTimeHhmm(item.time_hhmm);
    setTargetType(item.target_type);
    setTargetId(item.target_id);
    setProfileSlug(item.profile_slug);
    setVolume(item.volume);
    setPriority(item.priority);
    const hasSeasonal = Boolean(item.season_targets && item.season_targets.length > 0);
    setBySeason(hasSeasonal);
    setSeasonMap(buildInitialSeasonMap(item.season_targets, item.target_type, item.target_id, item.volume));
    setPickerSearch("");
    setPickerCategory("All");
    setModalOpen(true);
  }

  async function saveSchedule(e: React.FormEvent) {
    e.preventDefault();
    const seasonTargetsList = bySeason
      ? activeSeasons
          .map((p) => seasonMap[p.slug])
          .filter((t): t is ScheduleSeasonTarget => Boolean(t && t.target_id))
      : [];
    const ordinaryFallback = seasonMap["ordinary"] ?? seasonTargetsList[0];
    const payload = {
      name,
      enabled,
      days_of_week: days.join(","),
      time_hhmm: timeHhmm,
      target_type: bySeason && ordinaryFallback ? ordinaryFallback.target_type : targetType,
      target_id: Number(bySeason && ordinaryFallback ? ordinaryFallback.target_id : targetId),
      profile_slug: bySeason ? "all" : profileSlug,
      volume,
      priority,
      season_targets: seasonTargetsList,
    };
    try {
      if (editing) {
        await apiFetch(`/api/schedules/${editing.id}`, {
          method: "PUT",
          body: JSON.stringify(payload),
        });
      } else {
        await apiFetch("/api/schedules", {
          method: "POST",
          body: JSON.stringify(payload),
        });
      }
      setModalOpen(false);
      await load();
      onNotify("Schedule saved");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Failed to save schedule", true);
    }
  }

  async function deleteSchedule(id: number) {
    await apiFetch(`/api/schedules/${id}`, { method: "DELETE" });
    await load();
  }

  function toggleDay(idx: string) {
    setDays((prev) => (prev.includes(idx) ? prev.filter((d) => d !== idx) : [...prev, idx].sort()));
  }

  function resolveTargetByRef(tType: "media" | "playlist", tId: number): string {
    if (tType === "playlist") {
      return playlists.find((p) => p.id === tId)?.name ?? `Playlist #${tId}`;
    }
    return media.find((m) => m.id === tId)?.name ?? `Media #${tId}`;
  }

  function resolveTargetLabel(item: ScheduleItem): string {
    return resolveTargetByRef(item.target_type, item.target_id);
  }

  function profileDisplayName(slug: string): string {
    if (slug === "all") return "All Seasons";
    return profiles.find((p) => p.slug === slug)?.name ?? slug;
  }

  return (
    <div className="space-y-6">
      {/* Clock Chimes */}
      {clock && (
        <section className="rounded-2xl border border-[#dcd2c0] bg-[#fdfbf6] p-5 shadow-xs">
          <div className="mb-4 flex items-center justify-between">
            <div className="flex items-center gap-2.5">
              <Clock className="h-5 w-5 text-[#8c6723]" />
              <div>
                <h2 className="font-serif text-xl font-semibold text-[#231d19]">
                  Regular Clock Chimes
                </h2>
                <p className="text-xs text-[#63584e]">
                  Quarter-hour Westminster chimes &amp; hourly bell strikes
                </p>
              </div>
            </div>
            <label className="inline-flex cursor-pointer items-center gap-2 text-sm text-[#231d19]">
              <input
                type="checkbox"
                checked={clock.enabled}
                onChange={(e) => setClock({ ...clock, enabled: e.target.checked })}
                className="h-4 w-4 rounded"
              />
              Enabled
            </label>
          </div>

          <form onSubmit={saveClock} className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <div>
              <label htmlFor="clk-start" className="mb-1 block text-xs font-medium text-[#63584e]">
                Active Start
              </label>
              <input
                id="clk-start"
                type="time"
                value={clock.active_start}
                onChange={(e) => setClock({ ...clock, active_start: e.target.value })}
                className="w-full rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label htmlFor="clk-end" className="mb-1 block text-xs font-medium text-[#63584e]">
                Active End
              </label>
              <input
                id="clk-end"
                type="time"
                value={clock.active_end}
                onChange={(e) => setClock({ ...clock, active_end: e.target.value })}
                className="w-full rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label htmlFor="clk-vol" className="mb-1 block text-xs font-medium text-[#63584e]">
                Clock Volume (%)
              </label>
              <input
                id="clk-vol"
                type="number"
                min={0}
                max={100}
                value={clock.clock_volume}
                onChange={(e) => setClock({ ...clock, clock_volume: Number(e.target.value) })}
                className="w-full rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label htmlFor="clk-int" className="mb-1 block text-xs font-medium text-[#63584e]">
                Strike Interval (sec)
              </label>
              <input
                id="clk-int"
                type="number"
                min={0.5}
                max={15}
                step={0.5}
                value={clock.strike_interval_sec}
                onChange={(e) => setClock({ ...clock, strike_interval_sec: Number(e.target.value) })}
                className="w-full rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm"
              />
            </div>

            <div className="sm:col-span-2 lg:col-span-4 flex flex-wrap gap-6 border-t border-[#ebe3d4] pt-3">
              <label className="inline-flex items-center gap-2 text-sm text-[#231d19]">
                <input
                  type="checkbox"
                  checked={clock.quarter_enabled}
                  onChange={(e) => setClock({ ...clock, quarter_enabled: e.target.checked })}
                />
                Quarter-Hour Chimes (:15, :30, :45, :00)
              </label>
              <label className="inline-flex items-center gap-2 text-sm text-[#231d19]">
                <input
                  type="checkbox"
                  checked={clock.hourly_enabled}
                  onChange={(e) => setClock({ ...clock, hourly_enabled: e.target.checked })}
                />
                Hourly Strikes (1–12 strikes at :00)
              </label>
            </div>

            {(
              [
                ["q1_media_id", ":15 Chime"],
                ["q2_media_id", ":30 Chime"],
                ["q3_media_id", ":45 Chime"],
                ["q4_media_id", ":00 Chime"],
                ["strike_media_id", "Hour Strike Bell"],
              ] as const
            ).map(([field, label]) => {
              const selectedId = clock[field];
              const selectedMedia = playableMedia.find((m) => m.id === selectedId);
              return (
                <div key={field}>
                  <label htmlFor={`clk-${field}`} className="mb-1 block text-xs font-medium text-[#63584e]">
                    {label}
                  </label>
                  <div className="flex items-center gap-2">
                    <select
                      id={`clk-${field}`}
                      value={selectedId ?? ""}
                      onChange={(e) =>
                        setClock({ ...clock, [field]: e.target.value ? Number(e.target.value) : null })
                      }
                      className="min-w-0 flex-1 rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm"
                    >
                      <option value="">None</option>
                      {groupedPlayableMedia.map((grp) => (
                        <optgroup key={grp.category} label={grp.category}>
                          {grp.items.map((m) => (
                            <option key={m.id} value={m.id}>
                              {m.name}
                            </option>
                          ))}
                        </optgroup>
                      ))}
                    </select>
                    <PreviewButton
                      compact
                      disabled={!selectedMedia}
                      active={Boolean(selectedMedia && previewKey === `media:${selectedMedia.id}`)}
                      onClick={() => selectedMedia && onPreviewMedia(selectedMedia)}
                    />
                  </div>
                </div>
              );
            })}

            <div className="sm:col-span-2 lg:col-span-4">
              <button
                type="submit"
                className="inline-flex items-center gap-2 rounded-xl bg-[#7c2330] px-4 py-2 text-sm font-semibold text-[#fdfbf6] hover:bg-[#621a24]"
              >
                <Save className="h-4 w-4" />
                Save Clock Settings
              </button>
            </div>
          </form>
        </section>
      )}

      {/* Recurring Scheduled Events */}
      <section className="rounded-2xl border border-[#dcd2c0] bg-[#fdfbf6] p-4 sm:p-5 shadow-xs">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="font-serif text-xl font-semibold text-[#231d19]">
              Recurring Bell Schedules
            </h2>
            <p className="text-xs text-[#63584e]">
              Angelus, daily hymns, Sunday calls to worship, and midweek services
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <a
              href="/api/backup/schedule"
              download
              className="inline-flex items-center gap-1.5 rounded-xl border border-[#d2c6b2] bg-[#f6f1e7] px-3.5 py-2 text-sm font-medium text-[#231d19] hover:bg-[#efe8da]"
            >
              <Download aria-hidden="true" className="h-4 w-4 text-[#8c6723]" />
              Backup Schedule
            </a>
            <button
              type="button"
              onClick={openNew}
              className="inline-flex items-center gap-1.5 rounded-xl bg-[#7c2330] px-3.5 py-2 text-sm font-semibold text-[#fdfbf6] hover:bg-[#621a24]"
            >
              <Plus aria-hidden="true" className="h-4 w-4" />
              New Schedule
            </button>
          </div>
        </div>

        {schedules.length === 0 ? (
          <p className="text-sm text-[#63584e]">No recurring schedules created yet.</p>
        ) : (
          <div
            tabIndex={0}
            role="region"
            aria-label="Recurring bell schedules"
            className="responsive-table-wrap overflow-x-auto"
          >
            <table className="w-full text-left text-sm">
              <thead>
                <tr className="border-b border-[#dcd2c0] text-xs uppercase text-[#63584e]">
                  <th className="py-2.5 pr-4">Time</th>
                  <th className="py-2.5 pr-4">Event</th>
                  <th className="py-2.5 pr-4">Days</th>
                  <th className="py-2.5 pr-4">Season</th>
                  <th className="py-2.5 pr-4">Target</th>
                  <th className="py-2.5 pr-4">Status</th>
                  <th className="py-2.5 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#ebe3d4]">
                {schedules.map((sc) => (
                  <tr key={sc.id}>
                    <td data-label="Time" className="py-3 pr-4 font-mono font-medium tabular-nums text-[#7c2330]">
                      {sc.time_hhmm}
                    </td>
                    <td data-label="Event" className="py-3 pr-4 font-serif text-base font-medium text-[#231d19]">
                      {sc.name}
                    </td>
                    <td data-label="Days" className="py-3 pr-4 text-xs text-[#63584e]">
                      {sc.days_of_week === "0,1,2,3,4,5,6"
                        ? "Every day"
                        : WEEKDAYS.filter((w) => sc.days_of_week.split(",").includes(w.idx))
                            .map((w) => w.label)
                            .join(", ")}
                    </td>
                    <td data-label="Season" className="py-3 pr-4 text-xs text-[#63584e]">
                      {sc.season_targets && sc.season_targets.length > 0 ? (
                        <button
                          type="button"
                          onClick={() =>
                            setExpandedScheduleId((cur) => (cur === sc.id ? null : sc.id))
                          }
                          className="inline-flex items-center gap-1 rounded-full border border-[#c8a96e] bg-[#f8efe0] px-2.5 py-0.5 text-xs font-medium text-[#7c2330] hover:bg-[#f2e2c7]"
                        >
                          {expandedScheduleId === sc.id ? (
                            <ChevronDown className="h-3.5 w-3.5" />
                          ) : (
                            <ChevronRight className="h-3.5 w-3.5" />
                          )}
                          By Season ({sc.season_targets.length})
                        </button>
                      ) : (
                        profileDisplayName(sc.profile_slug)
                      )}
                    </td>
                    <td data-label="Target" className="py-3 pr-4 text-xs text-[#3d342c]">
                      {sc.season_targets && sc.season_targets.length > 0 ? (
                        <div className="space-y-1.5">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="font-medium text-[#231d19]">
                              {sc.season_targets.length} seasonal playlists configured
                            </span>
                            <button
                              type="button"
                              onClick={() =>
                                setExpandedScheduleId((cur) => (cur === sc.id ? null : sc.id))
                              }
                              className="text-[11px] font-semibold text-[#7c2330] underline underline-offset-2"
                            >
                              {expandedScheduleId === sc.id ? "Hide seasons" : "View seasons"}
                            </button>
                          </div>
                          {expandedScheduleId === sc.id && (
                            <ul className="space-y-1 rounded-xl border border-[#e2d8c7] bg-[#f9f6ef] p-2.5 text-left">
                              {sc.season_targets.map((st) => (
                                <li
                                  key={st.profile_slug}
                                  className="flex flex-wrap items-center justify-between gap-2 text-[11px]"
                                >
                                  <span className="inline-flex items-center gap-1.5 font-medium text-[#231d19]">
                                    <span
                                      className="h-2 w-2 shrink-0 rounded-full"
                                      style={{
                                        backgroundColor:
                                          SEASON_DOT_COLORS[st.profile_slug] ?? "#2b5b42",
                                      }}
                                    />
                                    {profileDisplayName(st.profile_slug)}
                                  </span>
                                  <span className="text-[#3d342c]">
                                    {resolveTargetByRef(st.target_type, st.target_id)}
                                    {st.volume !== null && st.volume !== undefined
                                      ? ` · ${st.volume}%`
                                      : ""}
                                  </span>
                                </li>
                              ))}
                            </ul>
                          )}
                        </div>
                      ) : (
                        resolveTargetLabel(sc)
                      )}
                    </td>
                    <td data-label="Status" className="py-3 pr-4">
                      <span
                        className={`rounded-full px-2 py-0.5 text-xs font-medium ${
                          sc.enabled ? "bg-[#e8f2ec] text-[#2d5a42]" : "bg-[#efe8da] text-[#63584e]"
                        }`}
                      >
                        {sc.enabled ? "Active" : "Paused"}
                      </span>
                    </td>
                    <td data-label="Actions" className="py-3 text-right">
                      <button
                        type="button"
                        onClick={() => openEdit(sc)}
                        aria-label={`Edit ${sc.name}`}
                        className="mr-1 rounded-lg p-2 text-[#63584e] hover:bg-[#efe8da] hover:text-[#231d19]"
                      >
                        <Edit2 className="h-4 w-4" />
                      </button>
                      <button
                        type="button"
                        onClick={() => deleteSchedule(sc.id)}
                        aria-label={`Delete ${sc.name}`}
                        className="rounded-lg p-2 text-[#63584e] hover:bg-[#faeaea] hover:text-[#9b2226]"
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <ModalDialog
        open={modalOpen}
        title={editing ? "Edit Scheduled Event" : "New Scheduled Event"}
        onClose={() => setModalOpen(false)}
        maxWidthClass={bySeason ? "max-w-2xl" : "max-w-lg"}
      >
        <form onSubmit={saveSchedule} className="space-y-4">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between sm:gap-4">
            <div className="flex-1">
              <label htmlFor="sc-name" className="mb-1 block text-xs font-medium text-[#3d342c]">
                Event Name
              </label>
              <input
                id="sc-name"
                required
                autoFocus
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Noon Angelus"
                className="w-full rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label htmlFor="sc-time" className="mb-1 block text-xs font-medium text-[#3d342c]">
                Time
              </label>
              <input
                id="sc-time"
                type="time"
                required
                value={timeHhmm}
                onChange={(e) => setTimeHhmm(e.target.value)}
                className="w-full rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm sm:w-auto"
              />
            </div>
          </div>

          <div>
            <span className="mb-1.5 block text-xs font-medium text-[#3d342c]">Days of Week</span>
            <div className="flex flex-wrap gap-1.5">
              {WEEKDAYS.map((w) => {
                const active = days.includes(w.idx);
                return (
                  <button
                    key={w.idx}
                    type="button"
                    onClick={() => toggleDay(w.idx)}
                    className={`rounded-lg px-2.5 py-1 text-xs font-medium ${
                      active
                        ? "bg-[#7c2330] text-[#fdfbf6]"
                        : "border border-[#d2c6b2] bg-white text-[#63584e]"
                    }`}
                  >
                    {w.label}
                  </button>
                );
              })}
            </div>
          </div>

          <div className="space-y-2">
            <span className="block text-xs font-medium text-[#3d342c]">Seasonal Behavior</span>
            <div className="grid grid-cols-2 gap-2 rounded-xl border border-[#d2c6b2] bg-[#f6f1e7] p-1">
              <button
                type="button"
                onClick={() => setBySeason(false)}
                className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                  !bySeason
                    ? "bg-[#7c2330] text-[#fdfbf6] shadow-xs"
                    : "text-[#63584e] hover:text-[#231d19]"
                }`}
              >
                Same Target (or 1 Season)
              </button>
              <button
                type="button"
                onClick={() => {
                  setBySeason(true);
                  setProfileSlug("all");
                  if (Object.keys(seasonMap).length === 0) {
                    setSeasonMap(buildInitialSeasonMap());
                  }
                }}
                className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                  bySeason
                    ? "bg-[#7c2330] text-[#fdfbf6] shadow-xs"
                    : "text-[#63584e] hover:text-[#231d19]"
                }`}
              >
                By Liturgical Season
              </button>
            </div>
          </div>

          {bySeason ? (
            <div className="space-y-2 rounded-xl border border-[#e2d8c7] bg-[#f9f6ef] p-3">
              <div>
                <span className="block text-xs font-semibold text-[#7c2330]">
                  Music / Playlist for Each Liturgical Season
                </span>
                <p className="text-[11px] text-[#63584e]">
                  Automatically switches with the liturgical calendar (Good Friday stays silent).
                </p>
              </div>
              <div className="max-h-64 space-y-2 overflow-y-auto pr-1">
                {activeSeasons.map((prof) => {
                  const entry = seasonMap[prof.slug] ?? {
                    profile_slug: prof.slug,
                    target_type: playlists.length > 0 ? "playlist" : "media",
                    target_id: playlists[0]?.id ?? playableMedia[0]?.id ?? 1,
                    volume: prof.default_volume ?? volume,
                  };
                  const setEntry = (patch: Partial<ScheduleSeasonTarget>) => {
                    setSeasonMap((prev) => ({
                      ...prev,
                      [prof.slug]: { ...entry, ...patch },
                    }));
                  };
                  const selPl =
                    entry.target_type === "playlist"
                      ? playlists.find((p) => p.id === entry.target_id)
                      : undefined;
                  const selMed =
                    entry.target_type === "media"
                      ? playableMedia.find((m) => m.id === entry.target_id)
                      : undefined;
                  return (
                    <div
                      key={prof.slug}
                      className="flex flex-col gap-2 rounded-xl border border-[#e2d8c7] bg-white p-2.5 sm:flex-row sm:items-center"
                    >
                      <div className="flex min-w-[10.5rem] items-center gap-2">
                        <span
                          className="h-2.5 w-2.5 shrink-0 rounded-full"
                          style={{
                            backgroundColor: SEASON_DOT_COLORS[prof.slug] ?? "#2b5b42",
                          }}
                        />
                        <span className="text-xs font-semibold text-[#231d19]">{prof.name}</span>
                      </div>
                      <div className="flex min-w-0 flex-1 flex-wrap items-center gap-1.5">
                        <select
                          aria-label={`${prof.name} target type`}
                          value={entry.target_type}
                          onChange={(e) => {
                            const nextType = e.target.value as "media" | "playlist";
                            const nextId =
                              nextType === "playlist"
                                ? (playlists[0]?.id ?? entry.target_id)
                                : (playableMedia[0]?.id ?? entry.target_id);
                            setEntry({ target_type: nextType, target_id: nextId });
                          }}
                          className="rounded-lg border border-[#d2c6b2] bg-white px-2 py-1.5 text-xs"
                        >
                          {playlists.length > 0 && <option value="playlist">Playlist</option>}
                          <option value="media">Bell / Hymn</option>
                        </select>
                        <select
                          aria-label={`${prof.name} target`}
                          value={entry.target_id}
                          onChange={(e) => setEntry({ target_id: Number(e.target.value) })}
                          className="min-w-0 flex-1 rounded-lg border border-[#d2c6b2] bg-white px-2 py-1.5 text-xs"
                        >
                          {entry.target_type === "playlist"
                            ? playlists.map((p) => (
                                <option key={p.id} value={p.id}>
                                  {p.name}
                                </option>
                              ))
                            : groupedPlayableMedia.map((grp) => (
                                <optgroup key={grp.category} label={grp.category}>
                                  {grp.items.map((m) => (
                                    <option key={m.id} value={m.id}>
                                      {m.name}
                                    </option>
                                  ))}
                                </optgroup>
                              ))}
                        </select>
                        <PreviewButton
                          compact
                          active={
                            entry.target_type === "playlist"
                              ? previewKey === `playlist:${entry.target_id}`
                              : previewKey === `media:${entry.target_id}`
                          }
                          onClick={() => {
                            if (selPl) onPreviewPlaylist(selPl);
                            else if (selMed) onPreviewMedia(selMed);
                          }}
                        />
                        <input
                          aria-label={`${prof.name} volume percent`}
                          title="Season volume (%)"
                          type="number"
                          min={0}
                          max={100}
                          value={entry.volume ?? volume}
                          onChange={(e) => setEntry({ volume: Number(e.target.value) })}
                          className="w-14 rounded-lg border border-[#d2c6b2] bg-white px-1.5 py-1.5 text-xs tabular-nums"
                        />
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          ) : (
            <>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div>
                  <label htmlFor="sc-ttype" className="mb-1 block text-xs font-medium text-[#3d342c]">
                    Target Type
                  </label>
                  <select
                    id="sc-ttype"
                    value={targetType}
                    onChange={(e) => {
                      const next = e.target.value as "media" | "playlist";
                      setTargetType(next);
                      setPickerSearch("");
                      setPickerCategory("All");
                      if (next === "playlist" && playlists[0]) setTargetId(playlists[0].id);
                      else if (playableMedia[0]) setTargetId(playableMedia[0].id);
                    }}
                    className="w-full rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm"
                  >
                    <option value="media">Audio / MIDI</option>
                    {playlists.length > 0 && <option value="playlist">Playlist</option>}
                  </select>
                </div>
                <div>
                  <label htmlFor="sc-prof" className="mb-1 block text-xs font-medium text-[#3d342c]">
                    Liturgical Season
                  </label>
                  <select
                    id="sc-prof"
                    value={profileSlug}
                    onChange={(e) => setProfileSlug(e.target.value)}
                    className="w-full rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm"
                  >
                    <option value="all">All Seasons</option>
                    {profiles.map((p) => (
                      <option key={p.slug} value={p.slug}>
                        {p.name}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <div className="space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-xs font-medium text-[#3d342c]">
                    {targetType === "playlist" ? "Select Playlist" : "Select Bell / Hymn"}
                  </span>
                  {(() => {
                    const selPlaylist =
                      targetType === "playlist"
                        ? playlists.find((p) => p.id === Number(targetId))
                        : undefined;
                    const selMedia =
                      targetType === "media"
                        ? playableMedia.find((m) => m.id === Number(targetId))
                        : undefined;
                    return (
                      <div className="flex items-center gap-2 text-xs text-[#63584e]">
                        <span className="max-w-[260px] truncate font-medium text-[#7c2330]">
                          Selected: {selPlaylist?.name ?? selMedia?.name ?? `#${targetId}`}
                        </span>
                        <PreviewButton
                          compact
                          active={
                            targetType === "playlist"
                              ? previewKey === `playlist:${targetId}`
                              : previewKey === `media:${targetId}`
                          }
                          onClick={() => {
                            if (selPlaylist) onPreviewPlaylist(selPlaylist);
                            else if (selMedia) onPreviewMedia(selMedia);
                          }}
                        />
                      </div>
                    );
                  })()}
                </div>

                <div className="flex flex-wrap gap-2">
                  <div className="relative min-w-0 flex-1">
                    <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[#8a7c6d]" />
                    <input
                      type="search"
                      aria-label="Filter schedule targets"
                      value={pickerSearch}
                      onChange={(e) => setPickerSearch(e.target.value)}
                      placeholder={
                        targetType === "playlist"
                          ? "Search playlists..."
                          : "Search bells or hymns by title..."
                      }
                      className="w-full rounded-xl border border-[#d2c6b2] bg-white py-1.5 pl-8 pr-3 text-sm"
                    />
                  </div>
                  {targetType === "media" && (
                    <select
                      aria-label="Filter by collection"
                      value={pickerCategory}
                      onChange={(e) => setPickerCategory(e.target.value)}
                      className="rounded-xl border border-[#d2c6b2] bg-white px-2.5 py-1.5 text-sm"
                    >
                      <option value="All">All Collections ({playableMedia.length})</option>
                      {groupedPlayableMedia.map((grp) => (
                        <option key={grp.category} value={grp.category}>
                          {grp.category} ({grp.items.length})
                        </option>
                      ))}
                    </select>
                  )}
                </div>

                <div className="max-h-52 divide-y divide-[#efe8da] overflow-y-auto rounded-xl border border-[#d2c6b2] bg-white">
                  {targetType === "playlist" ? (
                    filteredPickerPlaylists.length === 0 ? (
                      <p className="p-3 text-center text-xs text-[#63584e]">No matching playlists.</p>
                    ) : (
                      filteredPickerPlaylists.map((p) => {
                        const selected = Number(targetId) === p.id;
                        return (
                          <div
                            key={p.id}
                            role="button"
                            tabIndex={0}
                            onClick={() => setTargetId(p.id)}
                            onKeyDown={(e) => {
                              if (e.key === "Enter" || e.key === " ") {
                                e.preventDefault();
                                setTargetId(p.id);
                              }
                            }}
                            className={`flex cursor-pointer items-center justify-between gap-2 px-3 py-2.5 text-left transition ${
                              selected ? "bg-[#f8eff0]" : "hover:bg-[#f9f6ef]"
                            }`}
                          >
                            <div className="min-w-0 flex-1">
                              <div className="flex flex-wrap items-center gap-1.5">
                                {selected && <Check className="h-3.5 w-3.5 shrink-0 text-[#7c2330]" />}
                                <span className="truncate text-sm font-medium text-[#231d19]">
                                  {p.name}
                                </span>
                                <span className="rounded bg-[#f3ead6] px-1.5 py-0.5 text-[10px] font-medium text-[#6f4f16]">
                                  {playModeLabel(p.play_mode, p.play_count)}
                                </span>
                                {p.lead_in_media_name && (
                                  <span className="rounded bg-[#efe8da] px-1.5 py-0.5 text-[10px] font-medium text-[#5c4f42]">
                                    Opener: {p.lead_in_media_name}
                                  </span>
                                )}
                              </div>
                              {p.description && (
                                <p className="truncate text-[11px] text-[#63584e]">{p.description}</p>
                              )}
                            </div>
                            <div
                              className="shrink-0"
                              onClick={(e) => e.stopPropagation()}
                            >
                              <PreviewButton
                                compact
                                active={previewKey === `playlist:${p.id}`}
                                onClick={() => onPreviewPlaylist(p)}
                              />
                            </div>
                          </div>
                        );
                      })
                    )
                  ) : filteredPickerMedia.length === 0 ? (
                    <p className="p-3 text-center text-xs text-[#63584e]">No matching bells or hymns.</p>
                  ) : (
                    filteredPickerMedia.map((m) => {
                      const selected = Number(targetId) === m.id;
                      return (
                        <div
                          key={m.id}
                          role="button"
                          tabIndex={0}
                          onClick={() => setTargetId(m.id)}
                          onKeyDown={(e) => {
                            if (e.key === "Enter" || e.key === " ") {
                              e.preventDefault();
                              setTargetId(m.id);
                            }
                          }}
                          className={`flex cursor-pointer items-center justify-between gap-2 px-3 py-2.5 text-left transition ${
                            selected ? "bg-[#f8eff0]" : "hover:bg-[#f9f6ef]"
                          }`}
                        >
                          <div className="min-w-0 flex-1">
                            <div className="flex flex-wrap items-center gap-1.5">
                              {selected && <Check className="h-3.5 w-3.5 shrink-0 text-[#7c2330]" />}
                              <span className="truncate text-sm font-medium text-[#231d19]">
                                {m.name}
                              </span>
                            </div>
                            <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-[11px] text-[#63584e]">
                              <span className="rounded bg-[#f3ead6] px-1.5 py-0.5 text-[10px] font-medium text-[#6f4f16]">
                                {m.category}
                              </span>
                              <span className="uppercase">{m.kind}</span>
                              {m.duration_sec > 0 && (
                                <span className="tabular-nums">· {formatDuration(m.duration_sec)}</span>
                              )}
                            </div>
                          </div>
                          <div
                            className="shrink-0"
                            onClick={(e) => e.stopPropagation()}
                          >
                            <PreviewButton
                              compact
                              active={previewKey === `media:${m.id}`}
                              onClick={() => onPreviewMedia(m)}
                            />
                          </div>
                        </div>
                      );
                    })
                  )}
                </div>
              </div>
            </>
          )}

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="sc-vol" className="mb-1 block text-xs font-medium text-[#3d342c]">
                Volume (%)
              </label>
              <input
                id="sc-vol"
                type="number"
                min={0}
                max={100}
                value={volume}
                onChange={(e) => setVolume(Number(e.target.value))}
                className="w-full rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label htmlFor="sc-pri" className="mb-1 block text-xs font-medium text-[#3d342c]">
                Priority (1–99)
              </label>
              <input
                id="sc-pri"
                type="number"
                min={1}
                max={99}
                value={priority}
                onChange={(e) => setPriority(Number(e.target.value))}
                className="w-full rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm"
              />
            </div>
          </div>

          <label className="inline-flex items-center gap-2 text-sm text-[#231d19]">
            <input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} />
            Schedule enabled
          </label>

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setModalOpen(false)}
              className="rounded-xl border border-[#d2c6b2] px-4 py-2 text-sm text-[#63584e] hover:bg-[#efe8da]"
            >
              Cancel
            </button>
            <button
              type="submit"
              className="rounded-xl bg-[#7c2330] px-4 py-2 text-sm font-semibold text-[#fdfbf6] hover:bg-[#621a24]"
            >
              Save Schedule
            </button>
          </div>
        </form>
      </ModalDialog>
    </div>
  );
}
