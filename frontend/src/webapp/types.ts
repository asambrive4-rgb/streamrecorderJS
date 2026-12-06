import type { components as MainSchemas } from "@/shared/api/generated-main";
import type { WatchlistState } from "@/shared/components/watchlist/watchlistHelpers";

export type DashboardTab = "live" | "vod" | "patreon" | "library" | "watchlist" | "settings";

export type UnifiedSnapshotBase = MainSchemas["schemas"]["UnifiedStateSnapshot"];
export type MediaServerStatus = MainSchemas["schemas"]["MediaServerStatus"];
export type ToolsStatus = MainSchemas["schemas"]["ToolsStatus"];

export interface StreamerProfile {
  id: string;
  name: string;
  color: string;
  avatar_url?: string;
  last_broadcast_at?: string;
  last_broadcast_label?: string;
  is_live?: boolean | null;
  stream_title?: string | null;
  game?: string | null;
  viewers?: number | null;
  game_name?: string | null;
  viewer_count?: number | null;
}

export interface RecordingSession {
  streamer_id: string;
  state?: "recording" | "waiting" | "idle" | string;
  is_running?: boolean;
  is_actively_recording?: boolean;
  part_number?: number;
  saved_parts_count?: number;
  elapsed_sec?: number;
  elapsed_hms?: string;
  part_elapsed_sec?: number;
  part_elapsed_hms?: string;
  current_file_name?: string;
  current_file_bytes?: number;
  current_file_size?: string;
  total_session_bytes?: number;
  total_session_size?: string;
  save_dir?: string;
  quality?: string;
  segment_duration?: string;
  use_proxy?: boolean;
  auto_convert_mp4?: boolean;
  can_split?: boolean;
  status?: string;
  is_recording?: boolean;
  is_waiting?: boolean;
  elapsed_text?: string;
  current_file_size_bytes?: number;
  current_part?: number;
  completed_parts?: number;
  total_bytes?: number;
}

export interface LogEntry {
  ts: string;
  msg: string;
}

export interface ConverterStatus {
  is_converting: boolean;
  current_file?: string;
  progress?: number;
  speed?: string;
  done_count?: number;
  total_count?: number;
}

export interface LibraryFileItem {
  rel_path: string;
  filename: string;
  streamer_id: string;
  streamer_name: string;
  ext: string;
  size_bytes: number;
  size_label?: string;
  modified_label?: string;
  is_recording?: boolean;
  has_mp4?: boolean;
  is_vod?: boolean;
  thumb_url?: string;
}

export interface LibraryScanPayload {
  files: LibraryFileItem[];
  streamers?: Array<{ id: string; name: string; count: number }>;
  total_count?: number;
  total_size_label?: string;
  unconverted_ts_count?: number;
}

export interface VodQualityOption {
  id: string;
  label: string;
  url: string;
  is_muted_source?: boolean;
  unmuted_url?: string | null;
}

export interface VodCardItem {
  key: string;
  streamer_login: string;
  streamer_display_name: string;
  stream_id: string;
  source_url: string;
  title: string;
  started_at?: string | null;
  duration_seconds?: number | null;
  status: "analyzing" | "alive" | "muted" | "blocked_403" | "expired" | string;
  reason: string;
  qualities: VodQualityOption[];
  default_quality?: string | null;
  estimated_size_gb?: number | null;
  disk_warning?: string | null;
  created_at?: number;
}

export interface VodJobItem {
  id: string;
  card_key: string;
  streamer_login: string;
  streamer_display_name: string;
  title: string;
  started_at?: string | null;
  duration_seconds?: number | null;
  quality_id: string;
  quality_label: string;
  m3u8_url: string;
  unmuted_m3u8_url?: string | null;
  auto_unmute: boolean;
  is_muted_source: boolean;
  status: "queued" | "preparing" | "downloading" | "muxing" | "completed" | "failed" | "cancelled" | string;
  phase_message: string;
  progress: number;
  downloaded_segments: number;
  total_segments: number;
  downloaded_bytes: number;
  speed_bps: number;
  output_path?: string | null;
  output_filename?: string | null;
  file_size_bytes: number;
  disk_warning?: string | null;
  error?: string | null;
  created_at: number;
  updated_at: number;
}

export interface PatreonAuthState {
  status: "authenticated" | "unauthenticated" | "expired" | "logging_in" | string;
  authenticated: boolean;
  user_name: string;
  email: string;
  verified_at?: number | null;
  message: string;
  browser_available?: boolean;
  yt_dlp_ready?: boolean;
}

export interface PatreonJobItem {
  id: string;
  url: string;
  kind: "post" | "creator" | "video" | "playlist" | "channel" | "stream" | "invalid" | string;
  source?: "patreon" | "youtube" | "patreaction" | string;
  title: string;
  creator_name: string;
  creator_folder: string;
  status: "queued" | "preparing" | "downloading" | "muxing" | "completed" | "failed" | "cancelled" | string;
  phase_message: string;
  progress: number;
  current_item_index: number;
  total_items: number;
  current_item_title: string;
  downloaded_count: number;
  skipped_count: number;
  speed_text: string;
  size_text: string;
  output_path?: string | null;
  output_dir?: string | null;
  disk_warning?: string | null;
  error_code?: string | null;
  error?: string | null;
  created_at: number;
  updated_at: number;
}

export interface PatreonCreatorItem {
  key: string;
  name: string;
  folder: string;
  video_count: number;
  last_title: string;
  last_downloaded_at: number;
}

export interface DiskSpace {
  path?: string;
  total_gb?: number;
  used_gb?: number;
  free_gb?: number;
  free_percent?: number;
  ok?: boolean;
}

export interface UnifiedState {
  app: string;
  config: Record<string, any>;
  selected_streamer_id: string;
  streamers: StreamerProfile[];
  recordings: RecordingSession[];
  logs: LogEntry[];
  converter: ConverterStatus;
  vod_cards: VodCardItem[];
  vod_jobs: VodJobItem[];
  patreon_auth: PatreonAuthState;
  patreon_jobs: PatreonJobItem[];
  patreon_creators: PatreonCreatorItem[];
  patreon_disk: DiskSpace;
  watchlist: WatchlistState;
  media_server: MediaServerStatus;
  recorder_server: { url: string };
  disk: DiskSpace;
  tools: ToolsStatus;
}

export const PROFILE_COLORS = [
  "#6B8EF2",
  "#30A46C",
  "#E5484D",
  "#E59838",
  "#8B5CF6",
  "#EC4899",
  "#14B8A6",
  "#64748B",
];
