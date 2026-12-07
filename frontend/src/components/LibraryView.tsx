import { useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowDown,
  ArrowUp,
  Download,
  Edit2,
  FolderUp,
  ListMusic,
  Music,
  Play,
  Plus,
  Search,
  Trash2,
  Upload,
} from "lucide-react";
import { apiFetch } from "../api";
import type { MediaItem, Playlist, PlaylistItem, PlaylistPlayMode } from "../types";
import { ModalDialog } from "./ModalDialog";
import { PreviewButton } from "./PreviewButton";

interface LibraryViewProps {
  media: MediaItem[];
  playlists: Playlist[];
  previewKey: string | null;
  onPreviewMedia: (item: MediaItem) => void;
  onPreviewPlaylist: (playlist: Playlist) => void;
  onRefresh: () => void;
  onNotify: (msg: string, isError?: boolean) => void;
}

const BELL_TOLL_CATEGORIES = [
  "Service Bells",
  "Clock & Hour Tolls",
  "Strike",
  "Quarter Chime",
  "Liturgical",
  "Utility Bells",
  "Peal",
  "Other",
];

const MUSIC_CATEGORIES = [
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
];

const PREFERRED_CATEGORY_ORDER = [
  "Service Bells",
  ...MUSIC_CATEGORIES,
  "Liturgical",
  "Clock & Hour Tolls",
  "Quarter Chime",
  "Strike",
  "SoundFonts",
  "Utility Bells",
  "Peal",
  "Other",
];

const SUPPORTED_EXTS = new Set([".wav", ".mp3", ".flac", ".ogg", ".m4a", ".aac", ".mid", ".midi", ".sf2"]);

const SEASONS = ["Advent", "Christmas", "Epiphany", "Lent", "Easter", "Pentecost", "Ordinary Time"] as const;
const SONG_ROLES = ["Songs", "Short songs", "Scores"] as const;
const BELL_SECTIONS = ["Service Bells", "Quarter Chime", "Clock & Hour Tolls", "Strike", "Utility Bells", "Liturgical", "Other"];
const MORE_SECTIONS = ["Other hymns — Scores", "Organ preludes — not for the tower"];

function scoreVoiceLabel(name: string): string {
  const n = name.toLowerCase();
  if (n.includes("handchime")) return "Handchimes";
  if (n.includes("glockenspiel")) return "Glockenspiel";
  if (n.includes("cathedral")) return "Cathedral chimes";
  if (n.includes("organ")) return "Church organ";
  if (n.includes("tubular") || n.includes("freepats")) return "Tubular bells";
  return name;
}

function scoreVoiceNote(name: string): string {
  const n = name.toLowerCase();
  if (n.includes("handchime")) return "Softer handbells. Best fit for hymn scores.";
  if (n.includes("glockenspiel")) return "Bright and short.";
  if (n.includes("cathedral")) return "Orchestral chimes, a second recording.";
  if (n.includes("organ")) return "Organ, not bells.";
  if (n.includes("tubular") || n.includes("freepats")) return "Bright orchestral chimes. The harsh voice.";
  return "Bell voice for scores.";
}

interface QueuedFile {
  file: File;
  folderCategory: string;
}

interface WebKitEntry {
  isFile: boolean;
  isDirectory: boolean;
  name: string;
}

interface WebKitFileEntry extends WebKitEntry {
  file: (success: (file: File) => void, error?: (err: unknown) => void) => void;
}

interface WebKitDirectoryReader {
  readEntries: (success: (entries: WebKitEntry[]) => void, error?: (err: unknown) => void) => void;
}

interface WebKitDirectoryEntry extends WebKitEntry {
  createReader: () => WebKitDirectoryReader;
}

function formatDuration(sec: number): string {
  if (!sec || sec <= 0) return "0:00";
  const total = Math.round(sec);
  const m = Math.floor(total / 60);
  const s = total % 60;
  return `${m}:${String(s).padStart(2, "0")}`;
}

function playModeBadge(mode?: PlaylistPlayMode, trackCount?: number, playCount?: number): string | null {
  const n = trackCount ?? 0;
  const k = Math.max(1, playCount ?? 1);
  switch (mode) {
    case "rotate_one":
      return n > 0 ? `Rotates ${k} of ${n} songs` : `Rotate ${k}/trigger`;
    case "shuffle_one":
      return n > 0 ? `Shuffles ${k} of ${n} songs` : `Shuffle ${k}/trigger`;
    case "shuffle_all":
      return n > 0 ? `Shuffles all ${n} songs` : "Shuffle All";
    default:
      return null;
  }
}

function playlistTotalDuration(pl: Playlist): number {
  const tracksDur = pl.items.reduce(
    (sum, it, idx) =>
      sum + Number(it.duration_sec || 0) + (idx < pl.items.length - 1 ? Number(it.gap_sec || 0) : 0),
    0
  );
  const leadDur = pl.lead_in_media_id
    ? Number(pl.lead_in_duration_sec || 0) + (pl.items.length > 0 ? Number(pl.lead_in_gap_sec ?? 2.0) : 0)
    : 0;
  return leadDur + tracksDur;
}

function hasSupportedExtension(filename: string): boolean {
  const dot = filename.lastIndexOf(".");
  if (dot < 0) return false;
  return SUPPORTED_EXTS.has(filename.slice(dot).toLowerCase());
}

function parentFolderFromRelativePath(relPath: string | undefined): string {
  if (!relPath) return "";
  const parts = relPath.split("/").filter(Boolean);
  return parts.length >= 2 ? parts[parts.length - 2] : "";
}

async function readAllDirectoryEntries(dir: WebKitDirectoryEntry): Promise<WebKitEntry[]> {
  const reader = dir.createReader();
  const entries: WebKitEntry[] = [];
  while (true) {
    const batch = await new Promise<WebKitEntry[]>((resolve, reject) => {
      reader.readEntries(resolve, reject);
    });
    if (batch.length === 0) break;
    entries.push(...batch);
  }
  return entries;
}

async function collectFromEntry(entry: WebKitEntry, parentFolder = ""): Promise<QueuedFile[]> {
  if (entry.isFile) {
    const file = await new Promise<File>((resolve, reject) => {
      (entry as WebKitFileEntry).file(resolve, reject);
    });
    return [{ file, folderCategory: parentFolder }];
  }
  if (entry.isDirectory) {
    const children = await readAllDirectoryEntries(entry as WebKitDirectoryEntry);
    const out: QueuedFile[] = [];
    for (const child of children) {
      out.push(...(await collectFromEntry(child, entry.name)));
    }
    return out;
  }
  return [];
}

async function collectFromDataTransfer(dt: DataTransfer): Promise<QueuedFile[]> {
  const items = dt.items ? Array.from(dt.items) : [];
  const entries = items
    .map((item) => item.webkitGetAsEntry?.() as unknown as WebKitEntry | null | undefined)
    .filter((entry): entry is WebKitEntry => Boolean(entry));

  if (entries.length > 0) {
    const out: QueuedFile[] = [];
    for (const entry of entries) {
      out.push(...(await collectFromEntry(entry)));
    }
    return out;
  }

  return Array.from(dt.files).map((file) => ({
    file,
    folderCategory: parentFolderFromRelativePath((file as File & { webkitRelativePath?: string }).webkitRelativePath),
  }));
}

export function LibraryView({
  media,
  playlists,
  previewKey,
  onPreviewMedia,
  onPreviewPlaylist,
  onRefresh,
  onNotify,
}: LibraryViewProps) {
  const [subTab, setSubTab] = useState<"playlists" | "media">("playlists");
  const [uploadOpen, setUploadOpen] = useState(false);

  const [searchQuery, setSearchQuery] = useState("");
  const [season, setSeason] = useState<string>("Advent");
  const [kindFilter, setKindFilter] = useState<"all" | "songs" | "scores" | "bells">("all");
  const [scoreSoundId, setScoreSoundId] = useState("");
  const [samplingId, setSamplingId] = useState<number | null>(null);
  const sampleAudioRef = useRef<HTMLAudioElement | null>(null);
  const [uploadCat, setUploadCat] = useState("Ordinary Time — Songs");
  const [useFolderAsCategory, setUseFolderAsCategory] = useState(true);
  const [dragging, setDragging] = useState(false);
  const [uploadProgress, setUploadProgress] = useState<{
    done: number;
    total: number;
    currentName: string;
  } | null>(null);

  // Playlist create / edit modal
  const [plOpen, setPlOpen] = useState(false);
  const [editingPlaylistId, setEditingPlaylistId] = useState<number | null>(null);
  const [plName, setPlName] = useState("");
  const [plDesc, setPlDesc] = useState("");
  const [plPlayMode, setPlPlayMode] = useState<PlaylistPlayMode>("sequential");
  const [plPlayCount, setPlPlayCount] = useState<number>(1);
  const [plLeadInId, setPlLeadInId] = useState<number | null>(null);
  const [plLeadInGap, setPlLeadInGap] = useState<number>(2.0);
  const [plItems, setPlItems] = useState<PlaylistItem[]>([]);

  // Media rename / recategorize modal
  const [editingMedia, setEditingMedia] = useState<MediaItem | null>(null);
  const [editMediaName, setEditMediaName] = useState("");
  const [editMediaCat, setEditMediaCat] = useState("");

  const playableMedia = useMemo(() => media.filter((m) => m.kind !== "soundfont"), [media]);

  const categoryCounts = useMemo(() => {
    const counts = new Map<string, number>();
    for (const m of media) {
      const c = m.category || "Other";
      counts.set(c, (counts.get(c) ?? 0) + 1);
    }
    return counts;
  }, [media]);

  const editableCategoryChoices = useMemo(() => {
    const set = new Set<string>([...PREFERRED_CATEGORY_ORDER, ...Array.from(categoryCounts.keys())]);
    return Array.from(set);
  }, [categoryCounts]);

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

  // Bell Tolls & Peals first (for Pinned Opener selector)
  const groupedBellMedia = useMemo(() => {
    const bellOrder = [...BELL_TOLL_CATEGORIES, ...MUSIC_CATEGORIES];
    return [...groupedPlayableMedia].sort((a, b) => {
      const ia = bellOrder.indexOf(a.category);
      const ib = bellOrder.indexOf(b.category);
      if (ia !== -1 && ib !== -1) return ia - ib;
      if (ia !== -1) return -1;
      if (ib !== -1) return 1;
      return a.category.localeCompare(b.category);
    });
  }, [groupedPlayableMedia]);

  // Music collections first (for Shuffled / Rotated Music Pool)
  const groupedMusicMedia = useMemo(() => {
    const musicOrder = [...MUSIC_CATEGORIES, ...BELL_TOLL_CATEGORIES];
    return [...groupedPlayableMedia].sort((a, b) => {
      const ia = musicOrder.indexOf(a.category);
      const ib = musicOrder.indexOf(b.category);
      if (ia !== -1 && ib !== -1) return ia - ib;
      if (ia !== -1) return -1;
      if (ib !== -1) return 1;
      return a.category.localeCompare(b.category);
    });
  }, [groupedPlayableMedia]);

  const soundfonts = useMemo(() => media.filter((m) => m.kind === "soundfont"), [media]);

  useEffect(() => {
    void apiFetch<{ default_soundfont_id: string }>("/api/settings")
      .then((s) => setScoreSoundId(s.default_soundfont_id || ""))
      .catch(() => {});
    return () => {
      sampleAudioRef.current?.pause();
    };
  }, []);

  const librarySections = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    const matches = (m: MediaItem) =>
      !q ||
      m.name.toLowerCase().includes(q) ||
      m.category.toLowerCase().includes(q) ||
      m.filename.toLowerCase().includes(q);
    const byCategory = (category: string) =>
      playableMedia.filter((m) => m.category === category && matches(m));

    const roles =
      kindFilter === "songs" ? (["Songs", "Short songs"] as const) : kindFilter === "scores" ? (["Scores"] as const) : SONG_ROLES;

    if (kindFilter === "bells") {
      return BELL_SECTIONS.map((category) => ({ title: category, items: byCategory(category) })).filter(
        (section) => section.items.length > 0
      );
    }

    if (q) {
      const sections: { title: string; items: MediaItem[] }[] = [];
      for (const name of SEASONS) {
        for (const role of roles) {
          const items = byCategory(`${name} — ${role}`);
          if (items.length) sections.push({ title: `${name} · ${role}`, items });
        }
      }
      if (kindFilter !== "songs") {
        for (const category of MORE_SECTIONS) {
          const items = byCategory(category);
          if (items.length) sections.push({ title: category, items });
        }
      }
      if (kindFilter === "all") {
        for (const category of BELL_SECTIONS) {
          const items = byCategory(category);
          if (items.length) sections.push({ title: category, items });
        }
      }
      return sections;
    }

    if (season === "More") {
      return MORE_SECTIONS.map((category) => ({ title: category, items: byCategory(category) })).filter(
        (section) => section.items.length > 0
      );
    }
    return roles
      .map((role) => ({
        title: role,
        items: byCategory(`${season} — ${role}`),
      }))
      .filter((section) => section.items.length > 0);
  }, [playableMedia, searchQuery, season, kindFilter]);

  async function uploadQueue(rawQueue: QueuedFile[]) {
    if (rawQueue.length === 0) return;
    const valid = rawQueue.filter((q) => hasSupportedExtension(q.file.name));
    const skipped = rawQueue.length - valid.length;

    if (valid.length === 0) {
      onNotify(
        `No supported audio, MIDI, or SoundFont files found (${skipped} unsupported file(s) skipped).`,
        true
      );
      return;
    }

    let uploaded = 0;
    let failed = 0;
    setUploadProgress({ done: 0, total: valid.length, currentName: valid[0].file.name });
    try {
      for (let i = 0; i < valid.length; i++) {
        const { file, folderCategory } = valid[i];
        setUploadProgress({ done: i, total: valid.length, currentName: file.name });
        const fd = new FormData();
        fd.append("file", file);
        const category = useFolderAsCategory && folderCategory ? folderCategory : uploadCat;
        fd.append("category", category);
        try {
          await apiFetch("/api/library/upload", { method: "POST", body: fd });
          uploaded++;
        } catch {
          failed++;
        }
      }
      setUploadProgress({ done: valid.length, total: valid.length, currentName: "Done" });
      const parts = [`Uploaded ${uploaded} file(s)`];
      if (skipped > 0) parts.push(`${skipped} unsupported skipped`);
      if (failed > 0) parts.push(`${failed} failed`);
      onNotify(parts.join(" · "), failed > 0 && uploaded === 0);
      onRefresh();
    } finally {
      setUploadProgress(null);
    }
  }

  async function handleFileInput(files: FileList | null) {
    if (!files || files.length === 0) return;
    const queue: QueuedFile[] = Array.from(files).map((file) => ({
      file,
      folderCategory: parentFolderFromRelativePath(
        (file as File & { webkitRelativePath?: string }).webkitRelativePath
      ),
    }));
    await uploadQueue(queue);
  }

  async function handleDrop(e: React.DragEvent<HTMLElement>) {
    e.preventDefault();
    setDragging(false);
    const queue = await collectFromDataTransfer(e.dataTransfer);
    await uploadQueue(queue);
  }

  async function ringMedia(id: number) {
    try {
      await apiFetch(`/api/ring/media/${id}`, { method: "POST" });
      onRefresh();
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Could not ring", true);
    }
  }

  async function ringPlaylist(id: number) {
    try {
      await apiFetch(`/api/ring/playlist/${id}`, { method: "POST" });
      onRefresh();
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Could not play playlist", true);
    }
  }

  function openNewPlaylist() {
    setEditingPlaylistId(null);
    setPlName("");
    setPlDesc("");
    setPlPlayMode("sequential");
    setPlPlayCount(1);
    setPlLeadInId(null);
    setPlLeadInGap(2.0);
    setPlItems(playableMedia[0] ? [{ media_id: playableMedia[0].id, gap_sec: 2.0 }] : []);
    setPlOpen(true);
  }

  function openEditPlaylist(pl: Playlist) {
    setEditingPlaylistId(pl.id);
    setPlName(pl.name);
    setPlDesc(pl.description);
    setPlPlayMode(pl.play_mode ?? "sequential");
    setPlPlayCount(Math.max(1, Number(pl.play_count ?? 1)));
    setPlLeadInId(pl.lead_in_media_id ?? null);
    setPlLeadInGap(Number(pl.lead_in_gap_sec ?? 2.0));
    setPlItems(
      pl.items.map((it) => ({
        media_id: it.media_id,
        gap_sec: Number(it.gap_sec ?? 2.0),
      }))
    );
    setPlOpen(true);
  }

  function movePlaylistItem(index: number, delta: -1 | 1) {
    const target = index + delta;
    if (target < 0 || target >= plItems.length) return;
    const next = [...plItems];
    [next[index], next[target]] = [next[target], next[index]];
    setPlItems(next);
  }

  async function savePlaylist(e: React.FormEvent) {
    e.preventDefault();
    try {
      const payload = {
        name: plName,
        description: plDesc,
        play_mode: plPlayMode,
        play_count: plPlayCount,
        lead_in_media_id: plLeadInId,
        lead_in_gap_sec: plLeadInGap,
        items: plItems.map((it) => ({ media_id: it.media_id, gap_sec: it.gap_sec })),
      };
      if (editingPlaylistId !== null) {
        await apiFetch(`/api/playlists/${editingPlaylistId}`, {
          method: "PUT",
          body: JSON.stringify(payload),
        });
        onNotify("Playlist updated");
      } else {
        await apiFetch("/api/playlists", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        onNotify("Playlist created");
      }
      setPlOpen(false);
      setEditingPlaylistId(null);
      setPlName("");
      setPlDesc("");
      setPlItems([]);
      onRefresh();
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Failed to save playlist", true);
    }
  }

  async function saveMediaEdit(e: React.FormEvent) {
    e.preventDefault();
    if (!editingMedia) return;
    try {
      await apiFetch(`/api/library/${editingMedia.id}`, {
        method: "PATCH",
        body: JSON.stringify({
          name: editMediaName,
          category: editMediaCat,
        }),
      });
      setEditingMedia(null);
      onRefresh();
      onNotify("Track updated");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Failed to update track", true);
    }
  }

  function playScoreSample(soundfontId: number) {
    const audio = sampleAudioRef.current ?? new Audio();
    sampleAudioRef.current = audio;
    if (samplingId === soundfontId && !audio.paused) {
      audio.pause();
      setSamplingId(null);
      return;
    }
    audio.src = `/api/score-sounds/${soundfontId}/sample`;
    audio.onended = () => setSamplingId(null);
    void audio.play().catch(() => {
      setSamplingId(null);
      onNotify("Could not play that score sample.", true);
    });
    setSamplingId(soundfontId);
  }

  async function chooseScoreSound(soundfontId: number) {
    try {
      await apiFetch("/api/settings", {
        method: "PUT",
        body: JSON.stringify({ default_soundfont_id: String(soundfontId), midi_bell_remap: true }),
      });
      setScoreSoundId(String(soundfontId));
      onNotify("Scores will use this bell voice. Recordings stay as they are.");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Could not change the score sound", true);
    }
  }

  return (
    <div className="space-y-5">
      {/* Library Sub-navigation & Upload Toggle */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-[#dcd2c0] bg-[#fdfbf6] p-3 shadow-xs">
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setSubTab("playlists")}
            className={`inline-flex items-center gap-2 rounded-xl px-4 py-2 text-sm font-medium transition ${
              subTab === "playlists"
                ? "bg-[#7c2330] text-[#fdfbf6]"
                : "text-[#63584e] hover:bg-[#efe8da] hover:text-[#231d19]"
            }`}
          >
            <ListMusic className="h-4 w-4" />
            Playlists &amp; Sequences ({playlists.length})
          </button>
          <button
            type="button"
            onClick={() => setSubTab("media")}
            className={`inline-flex items-center gap-2 rounded-xl px-4 py-2 text-sm font-medium transition ${
              subTab === "media"
                ? "bg-[#7c2330] text-[#fdfbf6]"
                : "text-[#63584e] hover:bg-[#efe8da] hover:text-[#231d19]"
            }`}
          >
            <Music className="h-4 w-4" />
            Music &amp; Bells ({media.length})
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <a
            href="/api/backup/music"
            download
            className="inline-flex items-center gap-2 rounded-xl border border-[#d2c6b2] bg-[#f6f1e7] px-3.5 py-2 text-sm font-medium text-[#231d19] hover:bg-[#efe8da]"
          >
            <Download aria-hidden="true" className="h-4 w-4 text-[#8c6723]" />
            Backup Music (.zip)
          </a>
          <button
            type="button"
            onClick={() => setUploadOpen((v) => !v)}
            className={`inline-flex items-center gap-2 rounded-xl border px-3.5 py-2 text-sm font-medium transition ${
              uploadOpen
                ? "border-[#7c2330]/30 bg-[#f6e8ea] text-[#7c2330]"
                : "border-[#d2c6b2] bg-[#f6f1e7] text-[#231d19] hover:bg-[#efe8da]"
            }`}
          >
            <Upload aria-hidden="true" className="h-4 w-4" />
            {uploadOpen ? "Hide Uploader" : "Upload Files or Folders"}
          </button>
        </div>
      </div>

      {/* Collapsible Upload Card / Recursive Folder Dropzone */}
      {(uploadOpen || uploadProgress) && (
        <section
          onDragOver={(e) => {
            e.preventDefault();
            if (!dragging) setDragging(true);
          }}
          onDragLeave={(e) => {
            if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
              setDragging(false);
            }
          }}
          onDrop={handleDrop}
          className={`rounded-2xl border-2 border-dashed p-5 transition ${
            dragging
              ? "border-[#7c2330] bg-[#f6e8ea]/60"
              : "border-[#cbbda7] bg-[#fdfbf6]"
          }`}
        >
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div>
              <h2 className="font-serif text-xl font-semibold text-[#231d19]">
                Upload Audio, MIDI, SoundFonts, or Entire Folders
              </h2>
              <p className="text-xs text-[#63584e]">
                Drag &amp; drop folders or files here — supports WAV, MP3, FLAC, OGG, M4A, MIDI (.mid/.midi), and SoundFonts (.sf2)
              </p>
              <label className="mt-2.5 inline-flex cursor-pointer items-center gap-2 text-xs text-[#3d342c]">
                <input
                  type="checkbox"
                  checked={useFolderAsCategory}
                  onChange={(e) => setUseFolderAsCategory(e.target.checked)}
                />
                Use folder name as category when uploading folders
              </label>
            </div>
            <div className="flex flex-wrap items-center gap-2.5">
              <select
                aria-label="Fallback upload category"
                value={uploadCat}
                onChange={(e) => setUploadCat(e.target.value)}
                className="rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm"
              >
                {editableCategoryChoices.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
              <label className="inline-flex cursor-pointer items-center gap-2 rounded-xl border border-[#d2c6b2] bg-[#f6f1e7] px-3.5 py-2 text-sm font-medium text-[#231d19] hover:bg-[#efe8da]">
                <FolderUp className="h-4 w-4 text-[#8c6723]" />
                Select Folder
                <input
                  type="file"
                  multiple
                  disabled={Boolean(uploadProgress)}
                  {...({ webkitdirectory: "", directory: "" } as Record<string, string>)}
                  className="sr-only"
                  onChange={(e) => {
                    void handleFileInput(e.target.files);
                    e.target.value = "";
                  }}
                />
              </label>
              <label className="inline-flex cursor-pointer items-center gap-2 rounded-xl bg-[#7c2330] px-4 py-2 text-sm font-semibold text-[#fdfbf6] hover:bg-[#621a24]">
                <Upload className="h-4 w-4" />
                Select Files
                <input
                  type="file"
                  multiple
                  disabled={Boolean(uploadProgress)}
                  accept=".wav,.mp3,.flac,.ogg,.m4a,.aac,.mid,.midi,.sf2"
                  className="sr-only"
                  onChange={(e) => {
                    void handleFileInput(e.target.files);
                    e.target.value = "";
                  }}
                />
              </label>
            </div>
          </div>

          {uploadProgress && (
            <div className="mt-4 space-y-1.5 border-t border-[#ebe3d4] pt-3">
              <div className="flex items-center justify-between text-xs text-[#3d342c]">
                <span className="truncate">
                  Uploading {uploadProgress.done} / {uploadProgress.total} — {uploadProgress.currentName}
                </span>
                <span className="shrink-0 font-mono font-semibold text-[#7c2330]">
                  {Math.round((uploadProgress.done / Math.max(1, uploadProgress.total)) * 100)}%
                </span>
              </div>
              <div className="h-2 w-full overflow-hidden rounded-full bg-[#efe8da]">
                <div
                  className="h-full bg-[#7c2330] transition-all duration-150"
                  style={{
                    width: `${Math.round((uploadProgress.done / Math.max(1, uploadProgress.total)) * 100)}%`,
                  }}
                />
              </div>
            </div>
          )}
        </section>
      )}

      {/* PLAYLISTS TAB */}
      {subTab === "playlists" && (
        <section className="rounded-2xl border border-[#dcd2c0] bg-[#fdfbf6] p-5 shadow-xs">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="font-serif text-2xl font-semibold text-[#231d19]">
                Curated Playlists &amp; Service Sequences
              </h2>
              <p className="text-xs text-[#63584e]">
                Preview, edit song order, or ring any playlist directly on the tower.
              </p>
            </div>
            <button
              type="button"
              onClick={openNewPlaylist}
              className="inline-flex items-center gap-1.5 rounded-xl bg-[#7c2330] px-3.5 py-2 text-sm font-semibold text-[#fdfbf6] hover:bg-[#621a24]"
            >
              <Plus className="h-4 w-4" />
              New Playlist
            </button>
          </div>

          {playlists.length === 0 ? (
            <p className="text-sm text-[#63584e]">No playlists created yet.</p>
          ) : (
            <div className="grid gap-4 lg:grid-cols-2">
              {playlists.map((pl) => {
                const totalSec = playlistTotalDuration(pl);
                return (
                  <article
                    key={pl.id}
                    className="flex flex-col justify-between rounded-2xl border border-[#e2d8c7] bg-[#f6f1e7]/55 p-4"
                  >
                    <div>
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <div className="min-w-0">
                          <h3 className="font-serif text-xl font-semibold text-[#231d19]">
                            {pl.name}
                          </h3>
                          {pl.description && (
                            <p className="text-xs text-[#63584e]">{pl.description}</p>
                          )}
                        </div>
                        <div className="flex shrink-0 flex-wrap items-center gap-1.5">
                          {playModeBadge(pl.play_mode, pl.items.length, pl.play_count) && (
                            <span className="rounded-md border border-[#c8a96e] bg-[#f8efe0] px-2 py-0.5 text-xs font-medium text-[#7c2330]">
                              {playModeBadge(pl.play_mode, pl.items.length, pl.play_count)}
                            </span>
                          )}
                          <span className="rounded-md border border-[#d9c7a3] bg-[#f3ead6] px-2 py-0.5 text-xs font-medium tabular-nums text-[#6f4f16]">
                            {pl.items.length} song{pl.items.length === 1 ? "" : "s"} · {formatDuration(totalSec)}
                          </span>
                        </div>
                      </div>

                      {pl.lead_in_media_id && (
                        <div className="mt-2.5 flex items-center justify-between gap-2 rounded-lg border border-[#dfd3be] bg-[#fdfbf6] px-2.5 py-1.5 text-xs text-[#3d342c]">
                          <span className="min-w-0 truncate">
                            <span className="mr-1.5 font-semibold text-[#7c2330]">Always First (Bell):</span>
                            {pl.lead_in_media_name || `Media #${pl.lead_in_media_id}`}
                          </span>
                          <span className="shrink-0 tabular-nums text-[#63584e]">
                            {formatDuration(Number(pl.lead_in_duration_sec || 0))} (+{Number(pl.lead_in_gap_sec ?? 2.0)}s)
                          </span>
                        </div>
                      )}

                      <ol className="mt-3 space-y-1.5 border-t border-[#e7dfd0] pt-3">
                        {pl.items.map((it, idx) => (
                          <li
                            key={`${pl.id}-${idx}-${it.media_id}`}
                            className="flex items-center justify-between gap-2 text-xs text-[#3d342c]"
                          >
                            <span className="min-w-0 truncate">
                              <span className="mr-1.5 font-mono text-[#8a7c6d]">{idx + 1}.</span>
                              {it.media_name || `Track #${it.media_id}`}
                            </span>
                            <span className="shrink-0 tabular-nums text-[#63584e]">
                              {formatDuration(Number(it.duration_sec || 0))}
                              {idx < pl.items.length - 1 && it.gap_sec > 0 ? ` (+${it.gap_sec}s)` : ""}
                            </span>
                          </li>
                        ))}
                      </ol>
                    </div>

                    <div className="mt-4 flex flex-wrap items-center justify-end gap-2 border-t border-[#e7dfd0] pt-3">
                      <PreviewButton
                        active={previewKey === `playlist:${pl.id}`}
                        onClick={() => onPreviewPlaylist(pl)}
                      />
                      <button
                        type="button"
                        onClick={() => openEditPlaylist(pl)}
                        className="inline-flex items-center gap-1.5 rounded-xl border border-[#d2c6b2] bg-[#fdfbf6] px-3 py-1.5 text-xs font-medium text-[#231d19] hover:bg-[#efe8da]"
                      >
                        <Edit2 className="h-3.5 w-3.5" />
                        Edit
                      </button>
                      <button
                        type="button"
                        onClick={() => ringPlaylist(pl.id)}
                        className="inline-flex items-center gap-1 rounded-xl bg-[#7c2330] px-3 py-1.5 text-xs font-semibold text-[#fdfbf6] hover:bg-[#621a24]"
                      >
                        <Play className="h-3.5 w-3.5 fill-current" />
                        Ring Tower
                      </button>
                      <button
                        type="button"
                        onClick={async () => {
                          await apiFetch(`/api/playlists/${pl.id}`, { method: "DELETE" });
                          onRefresh();
                        }}
                        aria-label={`Delete ${pl.name}`}
                        className="rounded-lg p-1.5 text-[#63584e] hover:bg-[#faeaea] hover:text-[#9b2226]"
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </section>
      )}

      {/* MUSIC & BELLS TAB */}
      {subTab === "media" && (
        <section className="rounded-2xl border border-[#dcd2c0] bg-[#fdfbf6] p-5 shadow-xs">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="font-serif text-2xl font-semibold text-[#231d19]">
                Music &amp; Bell Collection
              </h2>
              <p className="text-xs text-[#63584e]">
                Filter by songs, scores, or bell signals, then open a season. Songs are recordings. Scores use the bell voice you sample below.
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <div className="relative w-full sm:w-72">
                <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-[#8a7c6d]" />
                <input
                  type="search"
                  aria-label="Search music and bells"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder="Search hymns or bells..."
                  className="w-full rounded-xl border border-[#d2c6b2] bg-white py-2 pl-9 pr-3 text-sm text-[#231d19] placeholder:text-[#9c8f7e]"
                />
              </div>
            </div>
          </div>

          <div className="mb-3 flex flex-wrap items-center gap-1.5" role="group" aria-label="Filter by">
            <span className="mr-1 text-xs font-medium uppercase tracking-wide text-[#63584e]">Filter by</span>
            {(
              [
                ["all", "All"],
                ["songs", "Songs"],
                ["scores", "Scores"],
                ["bells", "Bell signals"],
              ] as const
            ).map(([id, label]) => (
              <button
                key={id}
                type="button"
                aria-pressed={kindFilter === id}
                onClick={() => {
                  setKindFilter(id);
                  if (id === "songs" && season === "More") setSeason("Advent");
                }}
                className={`rounded-lg px-3 py-1.5 text-sm font-medium transition ${
                  kindFilter === id
                    ? "bg-[#231d19] text-[#fdfbf6]"
                    : "border border-[#dcd2c0] bg-white text-[#3d342c] hover:bg-[#efe8da]"
                }`}
              >
                {label}
              </button>
            ))}
          </div>

          {kindFilter !== "bells" && (
          <div className="mb-4 flex flex-wrap gap-1.5" role="tablist" aria-label="Season">
            {[...SEASONS, ...(kindFilter === "songs" ? [] : ["More"])].map((name) => (
              <button
                key={name}
                type="button"
                role="tab"
                aria-selected={season === name && !searchQuery.trim()}
                onClick={() => {
                  setSeason(name);
                  setSearchQuery("");
                }}
                className={`rounded-lg px-3 py-1.5 text-sm font-medium transition ${
                  season === name && !searchQuery.trim()
                    ? "bg-[#7c2330] text-[#fdfbf6]"
                    : "border border-[#dcd2c0] bg-[#f6f1e7] text-[#3d342c] hover:bg-[#efe8da]"
                }`}
              >
                {name}
              </button>
            ))}
          </div>
          )}

          {(kindFilter === "all" || kindFilter === "scores") && season !== "More" && soundfonts.length > 0 && (
            <div className="mb-5 rounded-xl border border-[#dcd2c0] bg-[#f6f1e7] p-3">
              <p className="font-serif text-base font-medium text-[#231d19]">Score sound</p>
              <p className="mb-2 text-xs text-[#63584e]">
                Hear the same short phrase on each voice, then use the one you want for every score.
              </p>
              <div className="grid gap-2 sm:grid-cols-2">
                {soundfonts.map((sf) => {
                  const selected = scoreSoundId === String(sf.id);
                  return (
                    <div
                      key={sf.id}
                      className={`flex items-center justify-between gap-2 rounded-lg border px-2.5 py-2 ${
                        selected ? "border-[#7c2330] bg-white" : "border-[#e4dac8] bg-white/70"
                      }`}
                    >
                      <div className="min-w-0">
                        <p className="text-sm font-medium text-[#231d19]">
                          {scoreVoiceLabel(sf.name)}
                          {selected ? " · in use" : ""}
                        </p>
                        <p className="text-xs text-[#63584e]">{scoreVoiceNote(sf.name)}</p>
                      </div>
                      <div className="flex shrink-0 items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() => playScoreSample(sf.id)}
                          className="rounded-lg border border-[#d2c6b2] px-2 py-1 text-xs font-medium text-[#231d19] hover:bg-[#efe8da]"
                        >
                          {samplingId === sf.id ? "Stop" : "Sample"}
                        </button>
                        {!selected && (
                          <button
                            type="button"
                            onClick={() => void chooseScoreSound(sf.id)}
                            className="rounded-lg bg-[#7c2330] px-2 py-1 text-xs font-semibold text-[#fdfbf6] hover:bg-[#621a24]"
                          >
                            Use
                          </button>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {librarySections.length === 0 ? (
            <p className="py-6 text-center text-sm text-[#63584e]">
              No matching hymns or bells found.
            </p>
          ) : (
            <div className="space-y-6">
              {librarySections.map((section) => (
                <div key={section.title}>
                  <h3 className="mb-1 font-serif text-lg font-semibold text-[#231d19]">
                    {section.title}{" "}
                    <span className="text-sm font-normal text-[#63584e]">({section.items.length})</span>
                  </h3>
                  <div className="divide-y divide-[#ebe3d4]">
                    {section.items.map((m) => (
                <div key={m.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <p className="truncate font-serif text-lg font-medium text-[#231d19]">
                        {m.name}
                      </p>
                      <span className="rounded bg-[#efe8da] px-1.5 py-0.5 text-[10px] font-semibold uppercase text-[#63584e]">
                        {m.kind === "midi" ? "Score" : "Recording"}
                      </span>
                    </div>
                    <p className="text-xs tabular-nums text-[#63584e]">
                      {m.duration_sec > 0 ? `${formatDuration(m.duration_sec)} · ` : ""}
                      {m.filename}
                    </p>
                  </div>

                  <div className="flex items-center gap-2">
                    {m.kind !== "soundfont" && (
                      <>
                        <PreviewButton
                          active={previewKey === `media:${m.id}`}
                          onClick={() => onPreviewMedia(m)}
                        />
                        <button
                          type="button"
                          onClick={() => ringMedia(m.id)}
                          className="inline-flex items-center gap-1.5 rounded-xl bg-[#7c2330] px-3 py-1.5 text-xs font-semibold text-[#fdfbf6] hover:bg-[#621a24]"
                        >
                          <Play className="h-3.5 w-3.5 fill-current" />
                          Ring Tower
                        </button>
                      </>
                    )}
                    <a
                      href={`/api/library/${m.id}/download`}
                      download
                      aria-label={`Download ${m.name}`}
                      className="inline-flex items-center justify-center rounded-lg p-1.5 text-[#63584e] hover:bg-[#efe8da] hover:text-[#231d19]"
                    >
                      <Download aria-hidden="true" className="h-4 w-4" />
                    </a>
                    <button
                      type="button"
                      onClick={() => {
                        setEditingMedia(m);
                        setEditMediaName(m.name);
                        setEditMediaCat(m.category);
                      }}
                      aria-label={`Edit ${m.name}`}
                      className="rounded-lg p-1.5 text-[#63584e] hover:bg-[#efe8da] hover:text-[#231d19]"
                    >
                      <Edit2 className="h-4 w-4" />
                    </button>
                    {!m.is_builtin && (
                      <button
                        type="button"
                        onClick={async () => {
                          await apiFetch(`/api/library/${m.id}`, { method: "DELETE" });
                          onRefresh();
                        }}
                        aria-label={`Delete ${m.name}`}
                        className="rounded-lg p-1.5 text-[#63584e] hover:bg-[#faeaea] hover:text-[#9b2226]"
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    )}
                  </div>
                </div>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>
      )}

      {/* Create / Edit Playlist Modal */}
      <ModalDialog
        open={plOpen}
        title={editingPlaylistId !== null ? "Edit Playlist" : "Create Playlist"}
        onClose={() => setPlOpen(false)}
        maxWidthClass="max-w-2xl"
      >
        <form onSubmit={savePlaylist} className="space-y-4">
          <div>
            <label htmlFor="pl-name" className="mb-1 block text-xs font-medium text-[#3d342c]">
              Playlist Name
            </label>
            <input
              id="pl-name"
              required
              autoFocus
              value={plName}
              onChange={(e) => setPlName(e.target.value)}
              placeholder="Sunday Morning Prelude"
              className="w-full rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label htmlFor="pl-desc" className="mb-1 block text-xs font-medium text-[#3d342c]">
              Description
            </label>
            <input
              id="pl-desc"
              value={plDesc}
              onChange={(e) => setPlDesc(e.target.value)}
              className="w-full rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm"
            />
          </div>

          {/* Section 1: Pinned Bell Toll / Peal (Always Plays First) */}
          <div className="rounded-xl border border-[#e2d8c7] bg-[#f6f1e7]/70 p-3 space-y-2">
            <div>
              <label htmlFor="pl-leadin" className="block text-xs font-semibold uppercase tracking-wide text-[#7c2330]">
                1. Pinned Bell Toll / Peal (Optional — Always Plays First)
              </label>
              <p className="text-[11px] text-[#63584e]">
                Always rings first before the music starts (never shuffled or rotated away).
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <select
                id="pl-leadin"
                value={plLeadInId ?? ""}
                onChange={(e) => setPlLeadInId(e.target.value ? Number(e.target.value) : null)}
                className="min-w-0 flex-1 rounded-xl border border-[#d2c6b2] bg-white px-2.5 py-2 text-sm"
              >
                <option value="">None (music only)</option>
                {groupedBellMedia.map((grp) => (
                  <optgroup
                    key={grp.category}
                    label={`${BELL_TOLL_CATEGORIES.includes(grp.category) ? "Bell / Toll" : "Music"} · ${grp.category}`}
                  >
                    {grp.items.map((m) => (
                      <option key={m.id} value={m.id}>
                        {m.name} ({formatDuration(m.duration_sec)})
                      </option>
                    ))}
                  </optgroup>
                ))}
              </select>
              {plLeadInId !== null && (
                <>
                  <PreviewButton
                    compact
                    active={previewKey === `media:${plLeadInId}`}
                    onClick={() => {
                      const found = playableMedia.find((m) => m.id === plLeadInId);
                      if (found) onPreviewMedia(found);
                    }}
                  />
                  <div className="flex items-center gap-1">
                    <span className="text-[11px] text-[#63584e]">Gap:</span>
                    <input
                      aria-label="Opener gap seconds"
                      title="Pause after bell opener (sec)"
                      type="number"
                      min={0}
                      max={60}
                      step={0.5}
                      value={plLeadInGap}
                      onChange={(e) => setPlLeadInGap(Number(e.target.value))}
                      className="w-16 rounded-xl border border-[#d2c6b2] bg-white px-2 py-2 text-sm"
                    />
                    <span className="text-[11px] text-[#63584e]">s</span>
                  </div>
                </>
              )}
            </div>
          </div>

          {/* Section 2: Music Pool & Shuffle Mode */}
          <div className="space-y-3 rounded-xl border border-[#e2d8c7] bg-white/70 p-3">
            <div>
              <label htmlFor="pl-mode" className="mb-1 block text-xs font-semibold uppercase tracking-wide text-[#3d342c]">
                2. Music Shuffle / Playback Mode
              </label>
              <select
                id="pl-mode"
                value={plPlayMode}
                onChange={(e) => setPlPlayMode(e.target.value as PlaylistPlayMode)}
                className="w-full rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm"
              >
                <option value="shuffle_one">Shuffle — Pick N random songs each time (no repeat)</option>
                <option value="rotate_one">Rotate — Pick N next songs in order each time</option>
                <option value="sequential">Sequential — Play all songs in order</option>
                <option value="shuffle_all">Shuffle All — Play all songs in random order</option>
              </select>
            </div>
            {(plPlayMode === "shuffle_one" || plPlayMode === "rotate_one") && (
              <div className="flex items-center justify-between gap-3 rounded-lg bg-[#f6f1e7]/70 px-3 py-2">
                <label htmlFor="pl-play-count" className="text-xs font-medium text-[#3d342c]">
                  Songs per trigger
                </label>
                <input
                  id="pl-play-count"
                  type="number"
                  min={1}
                  max={10}
                  value={plPlayCount}
                  onChange={(e) => setPlPlayCount(Math.max(1, Math.min(10, Number(e.target.value) || 1)))}
                  className="w-20 rounded-xl border border-[#d2c6b2] bg-white px-2.5 py-1.5 text-sm"
                />
              </div>
            )}

            <div className="space-y-2">
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-medium text-[#3d342c]">
                  Music Songs ({plItems.length})
                </span>
                <button
                  type="button"
                  onClick={() => {
                    const firstMusic = groupedMusicMedia[0]?.items[0] ?? playableMedia[0];
                    if (firstMusic) setPlItems([...plItems, { media_id: firstMusic.id, gap_sec: 2.0 }]);
                  }}
                  className="rounded-lg px-2 py-1 text-xs font-semibold text-[#7c2330] hover:bg-[#f6e8ea]"
                >
                  + Add Song
                </button>
              </div>
              <div className="max-h-72 space-y-2 overflow-y-auto pr-1">
                {plItems.map((it, idx) => (
                  <div
                    key={idx}
                    className="flex flex-col gap-1.5 rounded-xl border border-[#ebe3d4] bg-[#fdfbf6] p-2 sm:flex-row sm:items-center"
                  >
                    <div className="flex min-w-0 flex-1 items-center gap-1.5">
                      <span className="w-5 shrink-0 text-right font-mono text-xs text-[#8a7c6d]">
                        {idx + 1}.
                      </span>
                      <select
                        aria-label={`Song ${idx + 1}`}
                        value={it.media_id}
                        onChange={(e) => {
                          const next = [...plItems];
                          next[idx] = { ...it, media_id: Number(e.target.value) };
                          setPlItems(next);
                        }}
                        className="min-w-0 flex-1 rounded-xl border border-[#d2c6b2] bg-white px-2.5 py-1.5 text-sm"
                      >
                        {groupedMusicMedia.map((grp) => (
                          <optgroup
                            key={grp.category}
                            label={`${MUSIC_CATEGORIES.includes(grp.category) ? "Music" : "Bell / Toll"} · ${grp.category}`}
                          >
                            {grp.items.map((m) => (
                              <option key={m.id} value={m.id}>
                                {m.name} ({formatDuration(m.duration_sec)})
                              </option>
                            ))}
                          </optgroup>
                        ))}
                      </select>
                    </div>
                    <div className="flex items-center justify-end gap-1.5 pl-6 sm:pl-0">
                      <PreviewButton
                        compact
                        active={previewKey === `media:${it.media_id}`}
                        onClick={() => {
                          const found = playableMedia.find((m) => m.id === it.media_id);
                          if (found) onPreviewMedia(found);
                        }}
                      />
                      <input
                        aria-label="Gap seconds"
                        title="Pause after track (sec)"
                        type="number"
                        min={0}
                        max={60}
                        step={0.5}
                        value={it.gap_sec}
                        onChange={(e) => {
                          const next = [...plItems];
                          next[idx] = { ...it, gap_sec: Number(e.target.value) };
                          setPlItems(next);
                        }}
                        className="w-16 rounded-xl border border-[#d2c6b2] bg-white px-2 py-1.5 text-sm"
                      />
                      <button
                        type="button"
                        disabled={idx === 0}
                        onClick={() => movePlaylistItem(idx, -1)}
                        aria-label={`Move track ${idx + 1} up`}
                        className="rounded-lg p-1.5 text-[#63584e] hover:bg-[#efe8da] disabled:opacity-30"
                      >
                        <ArrowUp className="h-4 w-4" />
                      </button>
                      <button
                        type="button"
                        disabled={idx === plItems.length - 1}
                        onClick={() => movePlaylistItem(idx, 1)}
                        aria-label={`Move track ${idx + 1} down`}
                        className="rounded-lg p-1.5 text-[#63584e] hover:bg-[#efe8da] disabled:opacity-30"
                      >
                        <ArrowDown className="h-4 w-4" />
                      </button>
                      <button
                        type="button"
                        onClick={() => setPlItems(plItems.filter((_, i) => i !== idx))}
                        aria-label={`Remove track ${idx + 1}`}
                        className="rounded-lg p-1.5 text-[#63584e] hover:text-[#9b2226]"
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setPlOpen(false)}
              className="rounded-xl border border-[#d2c6b2] px-4 py-2 text-sm text-[#63584e] hover:bg-[#efe8da]"
            >
              Cancel
            </button>
            <button
              type="submit"
              className="rounded-xl bg-[#7c2330] px-4 py-2 text-sm font-semibold text-[#fdfbf6] hover:bg-[#621a24]"
            >
              {editingPlaylistId !== null ? "Save Changes" : "Save Playlist"}
            </button>
          </div>
        </form>
      </ModalDialog>

      {/* Edit Track Name / Category Modal */}
      <ModalDialog
        open={Boolean(editingMedia)}
        title="Edit Track Details"
        onClose={() => setEditingMedia(null)}
      >
        <form onSubmit={saveMediaEdit} className="space-y-4">
          <div>
            <label htmlFor="ed-name" className="mb-1 block text-xs font-medium text-[#3d342c]">
              Track Name
            </label>
            <input
              id="ed-name"
              required
              autoFocus
              value={editMediaName}
              onChange={(e) => setEditMediaName(e.target.value)}
              className="w-full rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label htmlFor="ed-cat" className="mb-1 block text-xs font-medium text-[#3d342c]">
              Category / Collection
            </label>
            <input
              id="ed-cat"
              required
              list="category-suggestions"
              value={editMediaCat}
              onChange={(e) => setEditMediaCat(e.target.value)}
              className="w-full rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm"
            />
            <datalist id="category-suggestions">
              {editableCategoryChoices.map((c) => (
                <option key={c} value={c} />
              ))}
            </datalist>
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setEditingMedia(null)}
              className="rounded-xl border border-[#d2c6b2] px-4 py-2 text-sm text-[#63584e] hover:bg-[#efe8da]"
            >
              Cancel
            </button>
            <button
              type="submit"
              className="rounded-xl bg-[#7c2330] px-4 py-2 text-sm font-semibold text-[#fdfbf6] hover:bg-[#621a24]"
            >
              Save Changes
            </button>
          </div>
        </form>
      </ModalDialog>
    </div>
  );
}
