export interface AuthUser {
  id: number;
  username: string;
  is_admin: boolean;
}

export interface UserSummary {
  id: number;
  username: string;
  is_admin: boolean;
  created_at: string;
  passkey_count: number;
}

export interface AuthStatus {
  needs_setup: boolean;
  authenticated: boolean;
  user: AuthUser | null;
  has_passkeys: boolean;
  webauthn_secure_context: boolean;
}

export interface PasskeyItem {
  id: number;
  name: string;
  created_at: string;
  last_used_at: string | null;
}

export interface AudioDevice {
  id: string;
  name: string;
  card_name: string;
  is_fiio: boolean;
  vendor_id: string | null;
  driver: string;
}

export interface PlaybackState {
  playing: boolean;
  title: string;
  source: string;
  priority: number;
  started_at: string | null;
  duration_sec: number;
  progress_label: string;
}

export interface ActiveProfile {
  slug: string;
  name: string;
  is_silent: boolean;
  default_volume: number;
  override_name: string | null;
  computed_season: string;
  tradition?: string;
  tradition_name?: string;
  color?: string;
}

export interface NextEvent {
  title: string;
  source: string;
  scheduled_at: string;
  seconds_until: number;
}

export interface ActivityLogEntry {
  id?: number;
  timestamp: string;
  event_type: string;
  title: string;
  source: string;
  status: string;
  detail: string;
}

export interface DashboardStatus {
  server_time: string;
  playback: PlaybackState;
  profile: ActiveProfile;
  next_event: NextEvent | null;
  muted: boolean;
  mute_reason: string | null;
  master_mute: boolean;
  mute_until: string;
  master_volume: number;
  fiio: AudioDevice | null;
  devices: AudioDevice[];
  recent_logs: ActivityLogEntry[];
}

export interface MediaItem {
  id: number;
  name: string;
  filename: string;
  kind: "audio" | "midi" | "soundfont";
  category: string;
  duration_sec: number;
  is_builtin: boolean;
  created_at: string;
}

export interface PlaylistItem {
  id?: number;
  media_id: number;
  position?: number;
  gap_sec: number;
  media_name?: string;
  kind?: string;
  duration_sec?: number;
}

export type PlaylistPlayMode = "sequential" | "rotate_one" | "shuffle_one" | "shuffle_all";

export interface Playlist {
  id: number;
  name: string;
  description: string;
  play_mode?: PlaylistPlayMode;
  play_count?: number;
  lead_in_media_id?: number | null;
  lead_in_gap_sec?: number;
  lead_in_media_name?: string | null;
  lead_in_kind?: string | null;
  lead_in_duration_sec?: number | null;
  rotation_index?: number;
  last_played_media_id?: number | null;
  created_at: string;
  items: PlaylistItem[];
}

export interface ClockConfig {
  id: number;
  enabled: boolean;
  active_start: string;
  active_end: string;
  quarter_enabled: boolean;
  q1_media_id: number | null;
  q2_media_id: number | null;
  q3_media_id: number | null;
  q4_media_id: number | null;
  hourly_enabled: boolean;
  strike_media_id: number | null;
  strike_interval_sec: number;
  clock_volume: number;
}

export interface ScheduleSeasonTarget {
  profile_slug: string;
  target_type: "media" | "playlist";
  target_id: number;
  volume?: number | null;
}

export interface ScheduleItem {
  id: number;
  name: string;
  enabled: boolean;
  days_of_week: string;
  time_hhmm: string;
  target_type: "media" | "playlist";
  target_id: number;
  profile_slug: string;
  volume: number;
  priority: number;
  season_targets?: ScheduleSeasonTarget[];
  created_at: string;
}

export interface QuickRing {
  id: number;
  name: string;
  icon: string;
  target_type: "media" | "playlist" | "toll";
  target_id: number;
  toll_count: number;
  toll_interval_sec: number;
  volume: number;
  position: number;
}

export interface LiturgicalProfile {
  id: number;
  slug: string;
  name: string;
  description: string;
  is_silent: boolean;
  default_volume: number;
}

export interface CalendarOverride {
  id: number;
  name: string;
  date_mmdd_or_iso: string;
  is_annual: boolean;
  override_type: "profile" | "event" | "mute";
  profile_slug: string | null;
  time_hhmm: string | null;
  target_type: "media" | "playlist" | null;
  target_id: number | null;
  volume: number;
  created_at: string;
}

export interface MuteWindow {
  id: number;
  name: string;
  enabled: boolean;
  is_recurring: boolean;
  days_of_week: string;
  start_time: string | null;
  end_time: string | null;
  start_datetime: string | null;
  end_datetime: string | null;
  created_at: string;
}

export interface AppSettings {
  master_volume: number;
  master_mute: boolean;
  mute_until: string;
  audio_device: string;
  fiio_vid: string;
  preroll_ms: number;
  tail_ms: number;
  keepalive_enabled: boolean;
  default_soundfont_id: string;
  timezone: string;
  liturgical_tradition: string;
  midi_bell_remap: boolean;
}

export interface PreviewQueueItem {
  mediaId: number;
  name: string;
  kind: "audio" | "midi";
  gapSec: number;
}

export interface PreviewSession {
  key: string;
  title: string;
  items: PreviewQueueItem[];
}

export interface BackupSummary {
  schedule_count: number;
  playlist_count: number;
  override_count: number;
  mute_window_count: number;
  quick_ring_count: number;
  music_count: number;
  music_bytes: number;
  builtin_count: number;
  builtin_bytes: number;
  soundfont_count: number;
  soundfont_bytes: number;
}
