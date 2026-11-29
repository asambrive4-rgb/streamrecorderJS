/* ==========================================================================
   SSE Synchronization with Exponential Backoff, Visibility Pause & Cleanup
   ========================================================================== */

import {
  state,
  $,
  applyTheme,
  renderToolWarnings,
  renderServerStatus,
  renderGlobalStatus,
} from "./core.js";
import {
  renderStreamers,
  renderHeroRecorder,
  updateStreamerSelectionInPlace,
  updateHeroMetricsOnly,
  renderLogs,
  appendLogLine,
} from "./live.js";
import {
  renderSullyGnomeChips,
  renderDiskStatus,
  renderVodCards,
  renderVodQueue,
  handleVodJobUpdate,
  handleVodJobRemoved,
} from "./vod.js";
import {
  renderPatreonAuth,
  renderPatreonDisk,
  renderPatreonQueue,
  renderPatreonCreators,
} from "./patreon.js";
import {
  fetchLibrary,
  scheduleLibraryRefresh,
  renderConverterProgress,
} from "./library.js";
import {
  renderSettingsForm,
  applySettingsUpdate,
  markSettingsApplied,
} from "./settings.js";
import { renderWatchlist } from "./watchlist.js";

const BACKOFF_INITIAL_MS = 1000;
const BACKOFF_MAX_MS = 15000;

let eventSource = null;
let reconnectTimer = null;
let reconnectAttempt = 0;
let sseOffline = false;
let lastRecIdsKey = "";
let lifecycleBound = false;

export function parseSseJson(e) {
  try {
    return JSON.parse(e.data);
  } catch (err) {
    console.warn("[SSE] Malformed JSON frame:", e?.type, err);
    return null;
  }
}

function clearReconnectTimer() {
  if (reconnectTimer) {
    clearTimeout(reconnectTimer);
    reconnectTimer = null;
  }
}

function closeEventSource() {
  if (eventSource) {
    try { eventSource.close(); } catch {}
    eventSource = null;
  }
}

export function cleanupSSE() {
  clearReconnectTimer();
  closeEventSource();
}

export function stopSSE() {
  state.intentionalShutdown = true;
  sseOffline = false;
  cleanupSSE();
}

function scheduleReconnect() {
  clearReconnectTimer();
  if (state.intentionalShutdown || document.hidden) return;
  const delay = Math.min(BACKOFF_MAX_MS, BACKOFF_INITIAL_MS * (2 ** reconnectAttempt));
  reconnectAttempt = Math.min(reconnectAttempt + 1, 10);
  reconnectTimer = setTimeout(() => {
    reconnectTimer = null;
    if (!state.intentionalShutdown && !document.hidden) {
      connectSSE();
    }
  }, delay);
}

function bindSseLifecycle() {
  if (lifecycleBound) return;
  lifecycleBound = true;

  document.addEventListener("visibilitychange", () => {
    if (document.hidden) {
      clearReconnectTimer();
      return;
    }
    if (state.intentionalShutdown) return;
    if (sseOffline || !eventSource || eventSource.readyState === EventSource.CLOSED) {
      reconnectAttempt = 0;
      clearReconnectTimer();
      connectSSE();
    }
  });

  window.addEventListener("pagehide", cleanupSSE);
}

export function applySnapshot(snap) {
  state.config = snap.config || {};
  state.selectedStreamerId = snap.selected_streamer_id || "";
  state.streamers = snap.streamers || [];
  state.recordings = snap.recordings || [];
  lastRecIdsKey = state.recordings.map((r) => `${r.streamer_id}:${r.state}`).sort().join(",");
  state.logs = snap.logs || [];
  state.converter = snap.converter || { is_converting: false };
  state.vodCards = snap.vod_cards || [];
  state.vodJobs = snap.vod_jobs || [];
  state.patreonAuth = snap.patreon_auth || null;
  state.patreonJobs = snap.patreon_jobs || [];
  state.patreonCreators = snap.patreon_creators || [];
  state.patreonDisk = snap.patreon_disk || snap.disk || null;
  state.watchlist = snap.watchlist || { items: [], folders: [], streamers: [], settings: { view: "list", sort: "manual" } };
  state.mediaServer = snap.media_server || null;
  state.recorderServer = snap.recorder_server || { url: window.location.origin };
  state.disk = snap.disk || null;
  state.tools = snap.tools || {};

  applyTheme(state.config.theme_mode);
  renderToolWarnings();
  renderServerStatus();
  renderStreamers();
  renderSullyGnomeChips();
  renderLogs();
  renderVodCards();
  renderVodQueue();
  renderPatreonAuth();
  renderPatreonDisk();
  renderPatreonQueue();
  renderPatreonCreators();
  renderWatchlist();
  renderDiskStatus();
  renderConverterProgress();
  renderSettingsForm();
  renderGlobalStatus();
  markSettingsApplied({ config: state.config, disk: state.disk, patreon_disk: state.patreonDisk });
  if (state.activeTab === "library") fetchLibrary();
}

export function connectSSE() {
  bindSseLifecycle();
  if (state.intentionalShutdown) return;

  clearReconnectTimer();
  closeEventSource();

  eventSource = new EventSource("/api/events");
  eventSource.onopen = () => {
    reconnectAttempt = 0;
    sseOffline = false;
    $("#connDot").className = "conn-dot online";
  };
  eventSource.onerror = () => {
    $("#connDot").className = "conn-dot offline";
    sseOffline = true;
    closeEventSource();
    if (!state.intentionalShutdown && !document.hidden) {
      scheduleReconnect();
    }
  };

  eventSource.addEventListener("snapshot", (e) => {
    const snap = parseSseJson(e);
    if (snap) applySnapshot(snap);
  });

  eventSource.addEventListener("media_server_update", (e) => {
    const d = parseSseJson(e);
    if (!d) return;
    state.mediaServer = d;
    renderServerStatus();
  });

  eventSource.addEventListener("streamers_update", (e) => {
    const d = parseSseJson(e);
    if (!d) return;
    const prevSig = JSON.stringify(state.streamers);
    const nextStreamers = d.streamers || [];
    const nextSig = JSON.stringify(nextStreamers);
    state.selectedStreamerId = d.selected_streamer_id;
    state.streamers = nextStreamers;
    if (prevSig !== nextSig) {
      renderStreamers();
      renderSullyGnomeChips();
    } else {
      updateStreamerSelectionInPlace(state.selectedStreamerId);
      renderHeroRecorder();
    }
  });

  eventSource.addEventListener("recording_update", (e) => {
    const d = parseSseJson(e);
    if (!d) return;
    state.recordings = d.sessions || [];
    const nextKey = state.recordings.map((r) => `${r.streamer_id}:${r.state}`).sort().join(",");
    if (nextKey !== lastRecIdsKey) {
      lastRecIdsKey = nextKey;
      renderStreamers();
      renderGlobalStatus();
    } else {
      updateHeroMetricsOnly();
    }
  });

  eventSource.addEventListener("recorder_log", (e) => {
    const entry = parseSseJson(e);
    if (entry) appendLogLine(entry);
  });

  eventSource.addEventListener("recorder_logs_cleared", () => {
    state.logs = [];
    renderLogs();
  });

  eventSource.addEventListener("converter_update", (e) => {
    const d = parseSseJson(e);
    if (!d) return;
    state.converter = d;
    renderConverterProgress();
    renderGlobalStatus();
  });

  eventSource.addEventListener("library_changed", scheduleLibraryRefresh);

  eventSource.addEventListener("vod_card_update", (e) => {
    const card = parseSseJson(e);
    if (!card) return;
    const idx = state.vodCards.findIndex((c) => c.key === card.key);
    if (idx >= 0) state.vodCards[idx] = card;
    else state.vodCards.unshift(card);
    renderVodCards();
    renderDiskStatus();
  });

  eventSource.addEventListener("vod_card_removed", (e) => {
    const d = parseSseJson(e);
    if (!d) return;
    state.vodCards = state.vodCards.filter((c) => c.key !== d.key);
    renderVodCards();
  });

  eventSource.addEventListener("vod_cards_cleared", () => {
    state.vodCards = [];
    renderVodCards();
  });

  eventSource.addEventListener("vod_job_update", (e) => {
    const job = parseSseJson(e);
    if (job) handleVodJobUpdate(job);
  });

  eventSource.addEventListener("vod_job_removed", (e) => {
    const d = parseSseJson(e);
    if (d) handleVodJobRemoved(d.id);
  });

  eventSource.addEventListener("patreon_auth_update", (e) => {
    const d = parseSseJson(e);
    if (!d) return;
    state.patreonAuth = d;
    renderPatreonAuth();
  });

  eventSource.addEventListener("patreon_job_update", (e) => {
    const job = parseSseJson(e);
    if (!job) return;
    const idx = state.patreonJobs.findIndex((j) => j.id === job.id);
    if (idx >= 0) state.patreonJobs[idx] = job;
    else state.patreonJobs.push(job);
    renderPatreonQueue();
    renderGlobalStatus();
  });

  eventSource.addEventListener("patreon_job_removed", (e) => {
    const d = parseSseJson(e);
    if (!d) return;
    state.patreonJobs = state.patreonJobs.filter((j) => j.id !== d.id);
    renderPatreonQueue();
    renderGlobalStatus();
  });

  eventSource.addEventListener("patreon_creators_update", (e) => {
    const d = parseSseJson(e);
    if (!d) return;
    state.patreonCreators = d.creators || [];
    renderPatreonCreators();
  });

  eventSource.addEventListener("watchlist_update", (e) => {
    const d = parseSseJson(e);
    if (!d) return;
    state.watchlist = d;
    renderWatchlist();
  });

  eventSource.addEventListener("settings_update", (e) => {
    const d = parseSseJson(e);
    if (d) applySettingsUpdate(d);
  });
}
