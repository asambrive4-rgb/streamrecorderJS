import type { components as MediaSchemas } from "@/shared/api/generated-media";

export type MediaTab = "archive" | "watchlist";
export type MediaLibraryPayloadBase = MediaSchemas["schemas"]["MediaLibraryResponse"];

export interface MediaStreamerChip {
  id: string;
  name: string;
  avatar_url?: string;
  count: number;
  latest_ts?: number;
}

export interface MediaVideoItem {
  id: string;
  filename: string;
  title: string;
  streamer_id: string;
  streamer_name: string;
  date: string;
  time?: string;
  part?: number | null;
  sort_ts: number;
  start_epoch_ms?: number | null;
  size_bytes: number;
  duration?: number | null;
  position: number;
  updated_at?: number | null;
  stream_url: string;
  thumb_url: string;
  preview_url: string;
  muted_ranges: Array<[number, number]>;
}

export interface MediaPrefs {
  playbackRate?: number;
  volume?: number;
  autoPlayNext?: boolean;
}

export interface MediaLibraryData {
  total_videos: number;
  total_bytes: number;
  streamers: MediaStreamerChip[];
  videos: MediaVideoItem[];
  prefs: MediaPrefs;
}
