import type { RecordingSession, StreamerProfile } from "@/webapp/types";

export type StreamerStatusKind =
  | "recording"
  | "waiting_connecting"
  | "waiting"
  | "live_unrecorded"
  | "offline"
  | "checking";

export const STATUS_SORT_RANK: Record<StreamerStatusKind, number> = {
  recording: 0,
  waiting_connecting: 1,
  live_unrecorded: 2,
  waiting: 3,
  checking: 4,
  offline: 5,
};

export interface LiveSummaryCounts {
  recordingCount: number;
  waitingCount: number;
  liveUnrecordedCount: number;
  liveTotalCount: number;
  offlineCount: number;
}

/** Return the active segment byte count with safe numeric fallback. */
export function getSessionCurrentBytes(rec?: RecordingSession | null): number {
  const raw = rec?.current_file_bytes ?? rec?.current_file_size_bytes ?? 0;
  const n = Number(raw);
  return Number.isFinite(n) && n > 0 ? n : 0;
}

/** Return the total session byte count including completed parts. */
export function getSessionTotalBytes(rec?: RecordingSession | null): number {
  const cur = getSessionCurrentBytes(rec);
  const raw = rec?.total_session_bytes ?? rec?.total_bytes ?? cur;
  const n = Number(raw);
  return Number.isFinite(n) && n >= 0 ? n : cur;
}

/** Return the 1-based current recording part number. */
export function getSessionPartNumber(rec?: RecordingSession | null): number {
  const n = Number(rec?.part_number ?? rec?.current_part ?? 1);
  return Number.isFinite(n) && n >= 1 ? Math.floor(n) : 1;
}

/** Return the number of completed parts already saved in the session. */
export function getSessionSavedPartsCount(rec?: RecordingSession | null): number {
  const n = Number(rec?.saved_parts_count ?? rec?.completed_parts ?? 0);
  return Number.isFinite(n) && n > 0 ? Math.floor(n) : 0;
}

/** Return the formatted total elapsed duration string. */
export function getSessionElapsedHms(rec?: RecordingSession | null): string {
  return rec?.elapsed_hms || rec?.elapsed_text || "00:00:00";
}

/** Return the formatted current part elapsed duration string if available. */
export function getSessionPartElapsedHms(rec?: RecordingSession | null): string {
  return rec?.part_elapsed_hms || "";
}

/** Determine whether a recording session is actively writing stream data. */
export function isSessionActivelyRecording(rec?: RecordingSession | null): boolean {
  if (!rec) return false;
  if (rec.state === "recording") return true;
  if (rec.is_actively_recording === true) return true;
  if (rec.is_recording === true) return true;
  return getSessionCurrentBytes(rec) > 0;
}

/** Extract numeric viewer count from backend or legacy alias fields. */
export function getStreamerViewers(s: StreamerProfile): number | null {
  const raw = s.viewers ?? s.viewer_count;
  if (raw === null || raw === undefined) return null;
  const n = Number(raw);
  return Number.isFinite(n) ? n : null;
}

/** Extract trimmed game/category name from backend or legacy alias fields. */
export function getStreamerGame(s: StreamerProfile): string {
  return String(s.game ?? s.game_name ?? "").trim();
}

/** Resolve the single unified status kind for a streamer and optional active session. */
export function resolveStreamerStatus(
  streamer: StreamerProfile,
  rec?: RecordingSession | null,
): StreamerStatusKind {
  if (rec && isSessionActivelyRecording(rec)) {
    return "recording";
  }
  if (rec && streamer.is_live === true) {
    return "waiting_connecting";
  }
  if (rec) {
    return "waiting";
  }
  if (streamer.is_live === true) {
    return "live_unrecorded";
  }
  if (streamer.is_live === false) {
    return "offline";
  }
  return "checking";
}

/** Stably sort streamers by operational status priority while preserving original order on ties. */
export function sortStreamersByStatus(
  streamers: StreamerProfile[],
  recMap: Map<string, RecordingSession>,
): StreamerProfile[] {
  return streamers
    .map((streamer, idx) => ({
      streamer,
      idx,
      rank: STATUS_SORT_RANK[resolveStreamerStatus(streamer, recMap.get(streamer.id))],
    }))
    .sort((a, b) => (a.rank !== b.rank ? a.rank - b.rank : a.idx - b.idx))
    .map((entry) => entry.streamer);
}

/** Summarize streamer and recording counts across all operational categories. */
export function summarizeLiveCounts(
  streamers: StreamerProfile[],
  recMap: Map<string, RecordingSession>,
): LiveSummaryCounts {
  let recordingCount = 0;
  let waitingCount = 0;
  let liveUnrecordedCount = 0;
  let liveTotalCount = 0;
  let offlineCount = 0;

  const seenIds = new Set<string>();

  for (const s of streamers) {
    seenIds.add(s.id);
    const rec = recMap.get(s.id);
    const status = resolveStreamerStatus(s, rec);
    if (status === "recording") {
      recordingCount += 1;
      liveTotalCount += 1;
    } else if (status === "waiting_connecting") {
      waitingCount += 1;
      liveTotalCount += 1;
    } else if (status === "waiting") {
      waitingCount += 1;
    } else if (status === "live_unrecorded") {
      liveUnrecordedCount += 1;
      liveTotalCount += 1;
    } else if (status === "offline") {
      offlineCount += 1;
    }
  }

  // Include any active recording session whose streamer isn't in the list yet.
  for (const [sid, rec] of recMap.entries()) {
    if (seenIds.has(sid)) continue;
    if (isSessionActivelyRecording(rec)) {
      recordingCount += 1;
      liveTotalCount += 1;
    } else {
      waitingCount += 1;
    }
  }

  return {
    recordingCount,
    waitingCount,
    liveUnrecordedCount,
    liveTotalCount,
    offlineCount,
  };
}
