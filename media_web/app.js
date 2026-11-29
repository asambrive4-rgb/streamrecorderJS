/* ==========================================================================
   Server Video Archive & Distraction-Free Streaming Player
   - Instant auto-resume to last watched position when opening any video
   - Zero "watched" badges or watched/unwatched separation
   - PC keyboard arrows (←/→) seek WITHOUT popping up top/center/bottom HUD
   - Standard W3C Pointer Events & Fullscreen / Media lifecycle for Desktop & Mobile
   ========================================================================== */

import { createWatchlistController } from "/shared/watchlist_component.js";
import { readTabFromHash, buildTabHash } from "/shared/tab_hash.js";

const $ = (s) => document.querySelector(s);
const SPEEDS = [1.0, 1.25, 1.5, 1.75, 2.0];
const HUD_HIDE_DELAY_MOUSE_MS = 1600;
const HUD_HIDE_DELAY_TOUCH_MS = 3200;
const VALID_TABS = ["archive", "watchlist"];
const DEFAULT_TAB = "archive";
const SSE_BACKOFF_INITIAL_MS = 1000;
const SSE_BACKOFF_MAX_MS = 15000;

const state = {
  activeTab: DEFAULT_TAB,
  videos: [],
  streamers: [],
  prefs: { playbackRate: 1.0, volume: 1.0 },
  streamerFilter: "all",
  search: "",
  sort: "newest",
  currentVideo: null,
  isSeekingBar: false,
  lastPointerType: "mouse",
};

let hudTimer = null;
let osdTimer = null;
let toastTimer = null;
let volSaveTimer = null;
let searchTimer = null;
let libraryAbort = null;
let lastProgressSave = 0;
let pendingResumePos = 0;
let activeLoadId = 0;
let playerHistoryPushed = false;
let returnScrollY = 0;
let libraryRefreshTimer = null;
let sseSource = null;
let sseReconnectTimer = null;
let sseReconnectAttempt = 0;
let sseOffline = false;

  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function formatTime(sec) {
    const s = Math.max(0, Math.floor(Number(sec) || 0));
    const h = Math.floor(s / 3600);
    const m = Math.floor((s % 3600) / 60);
    const r = s % 60;
    if (h > 0) return `${h}:${String(m).padStart(2, "0")}:${String(r).padStart(2, "0")}`;
    return `${String(m).padStart(2, "0")}:${String(r).padStart(2, "0")}`;
  }

  function formatBytes(bytes) {
    const b = Number(bytes) || 0;
    if (b < 1024 ** 2) return `${(b / 1024).toFixed(0)} KB`;
    if (b < 1024 ** 3) return `${(b / (1024 ** 2)).toFixed(0)} MB`;
    return `${(b / (1024 ** 3)).toFixed(2)} GB`;
  }

  function formatSpeedLabel(rate) {
    return `${Number(rate || 1.0).toFixed(2).replace(/\.00$/, ".0")}x`;
  }

  // --------------------------------------------------------------------------
  // Archive Fetching & Rendering (No "watched" badges, uniform list)
  // --------------------------------------------------------------------------
  async function loadLibrary() {
    if (libraryAbort) {
      try { libraryAbort.abort(); } catch {}
    }
    const ac = new AbortController();
    libraryAbort = ac;
    try {
      const res = await fetch("/api/library", { signal: ac.signal });
      const data = await res.json();
      if (ac.signal.aborted) return;
      state.videos = data.videos || [];
      state.streamers = data.streamers || [];
      if (!state.currentVideo) {
        state.prefs = { playbackRate: 1.0, volume: 1.0, ...(data.prefs || {}) };
      }
      $("#statsPill").textContent = `${data.total_videos || 0}개 · ${formatBytes(data.total_bytes || 0)}`;
      renderChips();
      renderGrid();
    } catch (err) {
      if (err && err.name === "AbortError") return;
      $("#statsPill").textContent = "불러오기 실패";
    } finally {
      if (libraryAbort === ac) libraryAbort = null;
    }
  }

  function renderChips() {
    const wrap = $("#streamerChips");
    const html = [
      `<button class="chip ${state.streamerFilter === "all" ? "active" : ""}" data-sid="all" type="button">전체 <span class="chip-cnt">${state.videos.length}</span></button>`,
      ...state.streamers.map(
        (s) => `
        <button class="chip ${state.streamerFilter === s.id ? "active" : ""}" data-sid="${esc(s.id)}" type="button">
          ${s.avatar_url ? `<img src="${esc(s.avatar_url)}" alt="" />` : ""}
          <span>${esc(s.name)}</span>
          <span class="chip-cnt">${s.count}</span>
        </button>`
      ),
    ];
    wrap.innerHTML = html.join("");
    wrap.querySelectorAll("[data-sid]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.streamerFilter = btn.dataset.sid;
        renderChips();
        renderGrid();
      });
    });
  }

  function renderGrid() {
    const q = state.search.trim().toLowerCase();
    let list = state.videos.filter((v) => {
      if (state.streamerFilter !== "all" && v.streamer_id !== state.streamerFilter) return false;
      if (q && !v.title.toLowerCase().includes(q) && !v.filename.toLowerCase().includes(q) && !v.date.includes(q)) {
        return false;
      }
      return true;
    });

    if (state.sort === "oldest") {
      list = [...list].sort((a, b) => a.sort_ts - b.sort_ts);
    }

    const grid = $("#videoGrid");
    const empty = $("#emptyState");
    if (!list.length) {
      grid.innerHTML = "";
      empty.classList.remove("hidden");
      return;
    }
    empty.classList.add("hidden");

    grid.innerHTML = list
      .map((v) => {
        const hasResume = v.position >= 3 && (!v.duration || v.position < v.duration - 5);
        const pct = v.duration > 0 ? Math.min(100, (v.position / v.duration) * 100) : 0;
        return `
          <article class="video-card" data-vid="${esc(v.id)}">
            <div class="thumb-box">
              <img src="${esc(v.thumb_url)}" alt="" loading="lazy" />
              ${hasResume ? `<span class="resume-pill">${esc(formatTime(v.position))} 이어보기</span>` : ""}
              ${v.duration > 0 ? `<span class="dur-badge">${esc(formatTime(v.duration))}</span>` : ""}
              ${hasResume && pct > 0 ? `<div class="thumb-progress"><div class="thumb-progress-fill" style="width:${pct.toFixed(1)}%"></div></div>` : ""}
            </div>
            <div class="card-body">
              <div class="card-title">${esc(v.title)}</div>
              <div class="card-meta">
                <span>${esc(v.streamer_name)} · ${esc(v.date)}</span>
                <span class="card-meta-right">
                  <span>${esc(formatBytes(v.size_bytes))}</span>
                  <button class="card-del-btn" data-del-vid="${esc(v.id)}" type="button" title="영상 파일 삭제">삭제</button>
                </span>
              </div>
            </div>
          </article>`;
      })
      .join("");

    grid.querySelectorAll(".video-card").forEach((card) => {
      card.addEventListener("click", (e) => {
        if (e.target.closest("[data-del-vid]")) return;
        const found = state.videos.find((x) => x.id === card.dataset.vid);
        if (found) openPlayer(found);
      });
    });

    grid.querySelectorAll("[data-del-vid]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const found = state.videos.find((x) => x.id === btn.dataset.delVid);
        if (found) deleteVideoWithConfirm(found, false);
      });
    });
  }

  async function deleteVideoWithConfirm(v, fromPlayer) {
    const ok = confirm(
      `아래 영상을 영구 삭제할까요?\n\n${v.filename} (${formatBytes(v.size_bytes)})\n\n삭제된 파일은 복구할 수 없습니다.`
    );
    if (!ok) return;

    if (fromPlayer) {
      await closePlayer({ save: false, rerender: false });
    }

    try {
      const res = await fetch("/api/delete", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id: v.id }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        if (fromPlayer) renderGrid();
        showToast(data.error || "영상 삭제에 실패했습니다.", { error: true });
        return;
      }
      state.videos = state.videos.filter((x) => x.id !== v.id);
      await loadLibrary();
    } catch {
      if (fromPlayer) renderGrid();
      showToast("서버와 통신하지 못해 삭제에 실패했습니다.", { error: true });
    }
  }

  // --------------------------------------------------------------------------
  // Distraction-Free Player & Instant Resume
  // --------------------------------------------------------------------------
  const video = $("#videoEl");
  const playerView = $("#playerView");
  const playerStage = $("#playerStage");
  const hudLayer = $("#hudLayer");
  const mutedZoneBadge = $("#mutedZoneBadge");
  const miniOsd = $("#miniOsd");
  const seekWrap = $("#seekWrap");
  const seekMutedLayer = $("#seekMutedLayer");
  const seekPlayedFill = $("#seekPlayedFill");
  const seekHoverFill = $("#seekHoverFill");
  const seekKnob = $("#seekKnob");
  const seekPreview = $("#seekPreview");
  const seekPreviewImg = $("#seekPreviewImg");
  const seekPreviewTime = $("#seekPreviewTime");
  const seekPreviewClock = $("#seekPreviewClock");
  const timeCurEl = $("#timeCur");
  const timeDurEl = $("#timeDur");
  const toastEl = $("#toast");
  const spinner = $("#loadingSpinner");

  // Client-side preview frame cache (quantizedSec -> ObjectURL)
  const previewCache = new Map();
  let previewAbort = null;
  let previewTimer = null;
  let lastPreviewBucket = -1;
  let dragTargetSec = 0;
  let cachedSeekRect = null;
  let lastTimeCurText = "";
  let lastTimeDurText = "";
  let lastSeekPctStr = "";
  let lastInMuted = null;

  function invalidateSeekRect() {
    cachedSeekRect = null;
  }

  function showToast(text, { error = false, ms = 3200 } = {}) {
    if (!toastEl) return;
    toastEl.textContent = text;
    toastEl.classList.toggle("error", Boolean(error));
    toastEl.classList.remove("hidden");
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      toastTimer = null;
      toastEl.classList.add("hidden");
    }, ms);
  }

  function scheduleVolumeSave(volume) {
    if (volSaveTimer) clearTimeout(volSaveTimer);
    volSaveTimer = setTimeout(() => {
      volSaveTimer = null;
      fetch("/api/prefs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ volume }),
      }).catch(() => {});
    }, 300);
  }

  function setLoading(isLoading) {
    spinner.classList.toggle("hidden", !isLoading);
  }

  function clearPreviewCache() {
    if (previewAbort) {
      try { previewAbort.abort(); } catch {}
      previewAbort = null;
    }
    if (previewTimer) {
      clearTimeout(previewTimer);
      previewTimer = null;
    }
    for (const url of previewCache.values()) {
      try { URL.revokeObjectURL(url); } catch {}
    }
    previewCache.clear();
    lastPreviewBucket = -1;
    seekPreviewImg.removeAttribute("src");
    seekPreview.classList.add("hidden");
  }

  function formatKoreanClock(epochMs) {
    try {
      const d = new Date(epochMs);
      const y = d.getFullYear();
      const mo = d.getMonth() + 1;
      const da = d.getDate();
      const h24 = d.getHours();
      const ampm = h24 < 12 ? "오전" : "오후";
      const h12 = h24 % 12 === 0 ? 12 : h24 % 12;
      const mm = String(d.getMinutes()).padStart(2, "0");
      const ss = String(d.getSeconds()).padStart(2, "0");
      return `${y}. ${mo}. ${da}. ${ampm} ${h12}:${mm}:${ss}`;
    } catch {
      return "";
    }
  }

  function requestPreviewFrame(targetSec) {
    const cur = state.currentVideo;
    if (!cur || !cur.preview_url) return;
    const loadId = activeLoadId;
    const bucket = Math.max(0, Math.round(targetSec / 2) * 2);
    if (bucket === lastPreviewBucket && seekPreviewImg.src) return;
    lastPreviewBucket = bucket;

    if (previewCache.has(bucket)) {
      seekPreviewImg.src = previewCache.get(bucket);
      return;
    }

    if (previewTimer) clearTimeout(previewTimer);
    previewTimer = setTimeout(async () => {
      if (!state.currentVideo || state.currentVideo.id !== cur.id || loadId !== activeLoadId) return;
      if (previewAbort) {
        try { previewAbort.abort(); } catch {}
      }
      previewAbort = new AbortController();
      try {
        const res = await fetch(`${cur.preview_url}?t=${bucket}`, { signal: previewAbort.signal });
        if (!res.ok) return;
        const blob = await res.blob();
        if (!state.currentVideo || state.currentVideo.id !== cur.id || loadId !== activeLoadId) return;
        const objUrl = URL.createObjectURL(blob);
        previewCache.set(bucket, objUrl);
        if (previewCache.size > 160) {
          const oldestKey = previewCache.keys().next().value;
          const oldUrl = previewCache.get(oldestKey);
          previewCache.delete(oldestKey);
          try { URL.revokeObjectURL(oldUrl); } catch {}
        }
        seekPreviewImg.src = objUrl;
      } catch {
        // Aborted during rapid scrub — normal
      }
    }, 65);
  }

  function getEffectiveDuration() {
    if (isFinite(video.duration) && video.duration > 0) return video.duration;
    return Number((state.currentVideo && state.currentVideo.duration) || 0);
  }

  function showSeekPreviewAt(clientX) {
    const dur = getEffectiveDuration();
    if (!dur || !isFinite(dur)) return 0;
    const rect = state.isSeekingBar
      ? (cachedSeekRect || (cachedSeekRect = seekWrap.getBoundingClientRect()))
      : seekWrap.getBoundingClientRect();
    if (rect.width <= 0) return 0;

    const ratio = Math.min(1, Math.max(0, (clientX - rect.left) / rect.width));
    const targetSec = ratio * dur;
    seekHoverFill.style.width = `${(ratio * 100).toFixed(2)}%`;

    const previewHalf = (window.innerWidth <= 640 ? 176 : 224) / 2;
    const rawPx = ratio * rect.width;
    const clampedPx = Math.min(
      Math.max(rawPx, previewHalf + 4),
      Math.max(previewHalf + 4, rect.width - previewHalf - 4)
    );
    seekPreview.style.left = `${clampedPx}px`;
    seekPreviewTime.textContent = formatTime(targetSec);

    const startMs = state.currentVideo && state.currentVideo.start_epoch_ms;
    if (startMs) {
      seekPreviewClock.textContent = formatKoreanClock(startMs + targetSec * 1000);
      seekPreviewClock.classList.remove("hidden");
    } else {
      seekPreviewClock.classList.add("hidden");
    }

    seekPreview.classList.remove("hidden");
    requestPreviewFrame(targetSec);
    return targetSec;
  }

  function hideSeekPreview() {
    seekPreview.classList.add("hidden");
    seekHoverFill.style.width = "0%";
  }

  function renderMutedTrackMarkers() {
    const cur = state.currentVideo;
    const dur = getEffectiveDuration();
    const ranges = (cur && Array.isArray(cur.muted_ranges)) ? cur.muted_ranges : [];
    if (!dur || !ranges.length) {
      seekMutedLayer.innerHTML = "";
      return;
    }
    seekMutedLayer.innerHTML = ranges
      .map(([st, en]) => {
        const left = Math.min(100, Math.max(0, (st / dur) * 100));
        const width = Math.min(100 - left, Math.max(0.35, ((en - st) / dur) * 100));
        return `<div class="seek-muted-seg" style="left:${left.toFixed(2)}%;width:${width.toFixed(2)}%"></div>`;
      })
      .join("");
  }

  function updateMutedZoneBadge(currentSec) {
    const cur = state.currentVideo;
    const ranges = (cur && Array.isArray(cur.muted_ranges)) ? cur.muted_ranges : [];
    const inMuted = ranges.some(([st, en]) => currentSec >= st && currentSec <= en);
    if (inMuted === lastInMuted) return;
    lastInMuted = inMuted;
    mutedZoneBadge.classList.toggle("hidden", !inMuted);
    miniOsd.classList.toggle("shifted", inMuted);
  }

  function showMiniOsd(text, ms = 680) {
    miniOsd.textContent = text;
    miniOsd.classList.remove("hidden");
    if (osdTimer) clearTimeout(osdTimer);
    osdTimer = setTimeout(() => miniOsd.classList.add("hidden"), ms);
  }

  function showHud(autoHide = true) {
    hudLayer.classList.add("hud-visible");
    playerStage.classList.remove("cursor-hidden");
    if (hudTimer) clearTimeout(hudTimer);
    if (autoHide && !video.paused && !state.isSeekingBar) {
      const delay = state.lastPointerType === "mouse" ? HUD_HIDE_DELAY_MOUSE_MS : HUD_HIDE_DELAY_TOUCH_MS;
      hudTimer = setTimeout(hideHud, delay);
    }
  }

  function hideHud() {
    if (hudTimer) clearTimeout(hudTimer);
    hudLayer.classList.remove("hud-visible");
    if (!video.paused && state.lastPointerType === "mouse") {
      playerStage.classList.add("cursor-hidden");
    }
  }

  function saveProgress(force = false, useBeacon = false) {
    const cur = state.currentVideo;
    if (!cur) return;
    // Do not overwrite saved resume position with 0 before pending resume is applied
    if (pendingResumePos > 0 && video.currentTime < 1) return;
    const now = Date.now();
    if (!force && now - lastProgressSave < 4500) return;
    const pos = Number(video.currentTime || 0);
    const dur = getEffectiveDuration();
    if (!isFinite(pos) || pos < 0) return;
    lastProgressSave = now;
    cur.position = pos;
    if (dur > 0) cur.duration = dur;
    const match = state.videos.find((x) => x.id === cur.id);
    if (match && match !== cur) {
      match.position = pos;
      if (dur > 0) match.duration = dur;
    }

    const body = JSON.stringify({ id: cur.id, position: pos, duration: dur > 0 ? dur : null });
    if (useBeacon && navigator.sendBeacon) {
      navigator.sendBeacon("/api/progress", new Blob([body], { type: "application/json" }));
      return;
    }
    fetch("/api/progress", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body,
    }).catch(() => {});
  }

  function applyPlaybackRatePref() {
    const rate = Number(state.prefs.playbackRate || 1.0);
    video.defaultPlaybackRate = rate;
    if (Math.abs(video.playbackRate - rate) > 0.01) {
      video.playbackRate = rate;
    }
    $("#btnSpeed").textContent = formatSpeedLabel(rate);
  }

  function applyPendingResume() {
    if (!state.currentVideo || pendingResumePos <= 0) return false;
    if (!isFinite(video.duration) || video.duration <= 0) return false;

    const target = Math.min(pendingResumePos, Math.max(0, video.duration - 2));
    if (target <= 0) {
      pendingResumePos = 0;
      return false;
    }

    // Ensure target falls within a seekable range (important on mobile Safari / Chrome)
    if (video.seekable && video.seekable.length > 0) {
      const seekEnd = video.seekable.end(video.seekable.length - 1);
      if (seekEnd <= 0) return false;
      const safeTarget = Math.min(target, Math.max(0, seekEnd - 0.5));
      pendingResumePos = 0;
      try {
        video.currentTime = safeTarget;
        showMiniOsd(`${formatTime(safeTarget)}에서 이어서 재생`, 1400);
        updateTimeUi();
        return true;
      } catch {
        return false;
      }
    }
    return false;
  }

  function startPlayback(loadId) {
    const playPromise = video.play();
    if (!playPromise || typeof playPromise.then !== "function") return;
    playPromise.catch((err) => {
      if (loadId !== activeLoadId || !state.currentVideo) return;
      if (err && err.name === "AbortError") return;
      // Autoplay blocked or needs explicit user tap — stop spinner and keep HUD visible
      setLoading(false);
      $("#btnPlayPause").textContent = "재생";
      showHud(false);
    });
  }

  function openPlayer(v) {
    const loadId = ++activeLoadId;
    returnScrollY = window.scrollY;
    clearPreviewCache();
    invalidateSeekRect();
    lastTimeCurText = "";
    lastTimeDurText = "";
    lastSeekPctStr = "";
    lastInMuted = null;
    state.currentVideo = v;
    state.isSeekingBar = false;
    lastProgressSave = 0;

    $("#playerTitle").textContent = v.title;
    $("#playerMeta").textContent = `${v.streamer_name} · ${v.date} · ${formatBytes(v.size_bytes)}`;
    $("#btnPlayPause").textContent = "재생";

    pendingResumePos = v.position >= 3 && (!v.duration || v.position < v.duration - 5) ? v.position : 0;

    playerView.classList.remove("hidden");
    playerView.setAttribute("aria-hidden", "false");
    document.body.style.overflow = "hidden";
    setLoading(true);
    updateFullscreenButton();

    if (!playerHistoryPushed) {
      history.pushState(
        { mediaTab: state.activeTab, mediaPlayerOpen: true, videoId: v.id },
        "",
        window.location.href
      );
      playerHistoryPushed = true;
    } else {
      history.replaceState(
        { mediaTab: state.activeTab, mediaPlayerOpen: true, videoId: v.id },
        "",
        window.location.href
      );
    }

    const rate = Number(state.prefs.playbackRate || 1.0);
    const vol = Math.min(1, Math.max(0, Number(state.prefs.volume ?? 1.0)));

    video.pause();
    video.defaultPlaybackRate = rate;
    video.src = v.stream_url;
    video.playbackRate = rate;
    video.volume = vol;
    video.load();

    $("#btnSpeed").textContent = formatSpeedLabel(rate);
    $("#volSlider").value = String(video.volume);
    updateMuteIcon();
    renderMutedTrackMarkers();
    updateTimeUi();

    if (state.lastPointerType === "mouse") {
      hideHud();
    } else {
      showHud(true);
    }

    startPlayback(loadId);
  }

  async function closePlayer({ save = true, rerender = true, fromPopstate = false } = {}) {
    if (!state.currentVideo) return;
    activeLoadId += 1;
    if (save) saveProgress(true, false);
    pendingResumePos = 0;
    state.isSeekingBar = false;
    invalidateSeekRect();
    lastInMuted = null;
    clearPreviewCache();
    mutedZoneBadge.classList.add("hidden");
    miniOsd.classList.add("hidden");
    miniOsd.classList.remove("shifted");
    seekMutedLayer.innerHTML = "";
    setLoading(false);

    if (hudTimer) clearTimeout(hudTimer);
    if (osdTimer) clearTimeout(osdTimer);

    if (isFullscreenActive()) {
      await exitFullscreenSafe();
    }

    video.pause();
    video.removeAttribute("src");
    video.load();

    state.currentVideo = null;
    playerView.classList.add("hidden");
    playerView.setAttribute("aria-hidden", "true");
    playerStage.classList.remove("cursor-hidden");
    document.body.style.overflow = "";
    if (rerender) renderGrid();

    const y = returnScrollY;
    requestAnimationFrame(() => window.scrollTo(0, y));

    const shouldPopHistory = playerHistoryPushed && !fromPopstate;
    playerHistoryPushed = false;
    if (shouldPopHistory) {
      history.back();
    }
  }

  function seekToSafe(targetSec) {
    const dur = video.duration;
    if (!state.currentVideo || !isFinite(dur) || dur <= 0) return null;
    const clamped = Math.max(0, Math.min(dur, targetSec));
    pendingResumePos = 0;
    video.currentTime = clamped;
    updateTimeUi();
    return clamped;
  }

  function seekRelativeQuiet(deltaSec) {
    if (!state.currentVideo || !isFinite(video.duration) || video.duration <= 0) return;
    const target = seekToSafe(video.currentTime + deltaSec);
    if (target === null) return;
    // STRICTLY NO HUD POPUP! Only ultra-minimal corner OSD
    const sign = deltaSec > 0 ? "+" : "";
    showMiniOsd(`${sign}${deltaSec}초 · ${formatTime(target)}`);
    saveProgress(true);
  }

  function togglePlayQuiet() {
    if (!state.currentVideo) return;
    if (video.paused || video.ended) {
      startPlayback(activeLoadId);
      showMiniOsd("▶ 재생");
    } else {
      video.pause();
      saveProgress(true);
      showMiniOsd("⏸ 일시정지");
    }
  }

  function cycleSpeedQuiet(dir = 1) {
    const cur = video.playbackRate;
    let idx = SPEEDS.findIndex((x) => Math.abs(x - cur) < 0.05);
    if (idx < 0) idx = 0;
    const nextIdx = (idx + dir + SPEEDS.length) % SPEEDS.length;
    const rate = SPEEDS[nextIdx];
    video.defaultPlaybackRate = rate;
    video.playbackRate = rate;
    state.prefs.playbackRate = rate;
    const lbl = formatSpeedLabel(rate);
    $("#btnSpeed").textContent = lbl;
    showMiniOsd(`배속 ${lbl}`);
    fetch("/api/prefs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ playbackRate: rate }),
    }).catch(() => {});
  }

  function adjustVolumeQuiet(delta) {
    const next = Math.min(1, Math.max(0, Math.round((video.volume + delta) * 20) / 20));
    video.volume = next;
    video.muted = next === 0;
    state.prefs.volume = next;
    $("#volSlider").value = String(next);
    updateMuteIcon();
    showMiniOsd(`볼륨 ${Math.round(next * 100)}%`);
    scheduleVolumeSave(next);
  }

  function updateMuteIcon() {
    $("#btnMute").textContent = video.muted || video.volume === 0 ? "🔇" : "🔊";
  }

  function updateTimeUi() {
    const cur = state.isSeekingBar
      ? dragTargetSec
      : (pendingResumePos > 0 && video.currentTime < 1 ? pendingResumePos : Number(video.currentTime || 0));
    const dur = getEffectiveDuration();
    const curText = formatTime(cur);
    if (curText !== lastTimeCurText) {
      lastTimeCurText = curText;
      timeCurEl.textContent = curText;
    }
    const durText = formatTime(dur);
    if (durText !== lastTimeDurText) {
      lastTimeDurText = durText;
      timeDurEl.textContent = durText;
    }
    const pctStr = dur > 0 ? `${Math.min(100, Math.max(0, (cur / dur) * 100)).toFixed(2)}%` : "0%";
    if (pctStr !== lastSeekPctStr) {
      lastSeekPctStr = pctStr;
      seekPlayedFill.style.width = pctStr;
      seekKnob.style.left = pctStr;
    }
    updateMutedZoneBadge(cur);
  }

  // --------------------------------------------------------------------------
  // Standard Fullscreen API + iOS Safari Video Fullscreen Fallback
  // --------------------------------------------------------------------------
  function isFullscreenActive() {
    return Boolean(
      document.fullscreenElement ||
      document.webkitFullscreenElement ||
      video.webkitDisplayingFullscreen
    );
  }

  function updateFullscreenButton() {
    $("#btnFullscreen").textContent = isFullscreenActive() ? "축소" : "전체화면";
  }

  async function exitFullscreenSafe() {
    try {
      if (document.fullscreenElement && document.exitFullscreen) {
        await document.exitFullscreen();
      } else if (document.webkitFullscreenElement && document.webkitExitFullscreen) {
        document.webkitExitFullscreen();
      } else if (video.webkitDisplayingFullscreen && video.webkitExitFullscreen) {
        video.webkitExitFullscreen();
      }
    } catch {
      // Ignore user-cancelled fullscreen exit
    }
  }

  async function toggleFullscreen() {
    if (isFullscreenActive()) {
      await exitFullscreenSafe();
      return;
    }
    try {
      if (playerStage.requestFullscreen) {
        await playerStage.requestFullscreen();
        return;
      }
      if (playerStage.webkitRequestFullscreen) {
        playerStage.webkitRequestFullscreen();
        return;
      }
    } catch {
      // Fallback to native video fullscreen (e.g. iPhone Safari)
    }
    if (typeof video.webkitEnterFullscreen === "function") {
      try {
        video.webkitEnterFullscreen();
      } catch {
        // Ignore if media not yet ready
      }
    }
  }

  function handleFullscreenChange() {
    invalidateSeekRect();
    updateFullscreenButton();
  }

  document.addEventListener("fullscreenchange", handleFullscreenChange);
  document.addEventListener("webkitfullscreenchange", handleFullscreenChange);
  window.addEventListener("resize", invalidateSeekRect);
  video.addEventListener("webkitbeginfullscreen", handleFullscreenChange);
  video.addEventListener("webkitendfullscreen", handleFullscreenChange);

  // --------------------------------------------------------------------------
  // Media Lifecycle Events
  // --------------------------------------------------------------------------
  video.addEventListener("loadstart", () => {
    if (state.currentVideo) setLoading(true);
  });

  video.addEventListener("loadedmetadata", () => {
    if (!state.currentVideo) return;
    applyPlaybackRatePref();
    applyPendingResume();
    renderMutedTrackMarkers();
    updateTimeUi();
  });

  video.addEventListener("loadeddata", () => {
    if (!state.currentVideo) return;
    applyPendingResume();
    updateTimeUi();
  });

  video.addEventListener("canplay", () => {
    if (!state.currentVideo) return;
    applyPendingResume();
    setLoading(false);
    updateTimeUi();
  });

  video.addEventListener("waiting", () => {
    if (state.currentVideo) setLoading(true);
  });

  video.addEventListener("stalled", () => {
    if (state.currentVideo && !video.paused) setLoading(true);
  });

  video.addEventListener("seeking", () => {
    if (state.currentVideo) setLoading(true);
  });

  video.addEventListener("seeked", () => {
    setLoading(false);
    updateTimeUi();
    saveProgress(false);
  });

  video.addEventListener("playing", () => {
    setLoading(false);
    applyPlaybackRatePref();
    $("#btnPlayPause").textContent = "일시정지";
    if (hudLayer.classList.contains("hud-visible") && !state.isSeekingBar) {
      showHud(true);
    }
  });

  video.addEventListener("pause", () => {
    setLoading(false);
    $("#btnPlayPause").textContent = "재생";
    if (state.currentVideo) saveProgress(true);
  });

  video.addEventListener("ended", () => {
    setLoading(false);
    $("#btnPlayPause").textContent = "재생";
    saveProgress(true);
    showHud(false);
  });

  video.addEventListener("ratechange", () => {
    $("#btnSpeed").textContent = formatSpeedLabel(video.playbackRate);
  });

  video.addEventListener("volumechange", () => {
    $("#volSlider").value = String(video.volume);
    updateMuteIcon();
  });

  video.addEventListener("timeupdate", () => {
    updateTimeUi();
    saveProgress(false);
  });

  video.addEventListener("error", () => {
    if (!state.currentVideo) return;
    setLoading(false);
    $("#btnPlayPause").textContent = "재생";
    const code = video.error ? video.error.code : 0;
    const msgMap = {
      1: "영상 로드가 중단되었습니다.",
      2: "네트워크 오류로 영상을 불러오지 못했습니다.",
      3: "영상 디코딩 오류가 발생했습니다.",
      4: "이 기기에서 지원하지 않는 영상 형식입니다.",
    };
    showMiniOsd(msgMap[code] || "영상을 재생할 수 없습니다.", 3500);
    showHud(false);
  });

  // Track latest active pointer modality globally (so opening from archive via touch knows immediately)
  document.addEventListener(
    "pointerdown",
    (e) => {
      if (e.pointerType) state.lastPointerType = e.pointerType;
    },
    { passive: true, capture: true }
  );

  // --------------------------------------------------------------------------
  // Unified Pointer Input (Mouse Hover/Click vs Touch Tap — Zero Event Collisions)
  // --------------------------------------------------------------------------
  let lastMouseMove = 0;
  playerStage.addEventListener("pointermove", (e) => {
    if (e.pointerType !== "mouse") return;
    state.lastPointerType = "mouse";
    if (e.movementX === 0 && e.movementY === 0) return;
    const now = Date.now();
    if (now - lastMouseMove < 60) return;
    lastMouseMove = now;
    const hoveringSeek = state.isSeekingBar || !seekPreview.classList.contains("hidden");
    showHud(!hoveringSeek);
  });

  playerStage.addEventListener("pointerleave", (e) => {
    if (e.pointerType !== "mouse") return;
    if (!video.paused && !state.isSeekingBar) {
      hideSeekPreview();
      hideHud();
    }
  });

  let videoPointerDown = null;
  video.addEventListener("pointerdown", (e) => {
    state.lastPointerType = e.pointerType || "mouse";
    if (e.pointerType === "mouse" && e.button !== 0) return;
    videoPointerDown = {
      pointerId: e.pointerId,
      pointerType: e.pointerType || "mouse",
      x: e.clientX,
      y: e.clientY,
    };
  });

  video.addEventListener("pointerup", (e) => {
    if (!videoPointerDown || videoPointerDown.pointerId !== e.pointerId) return;
    const start = videoPointerDown;
    videoPointerDown = null;

    const moved = Math.hypot(e.clientX - start.x, e.clientY - start.y);
    if (moved > 12) return;

    if (start.pointerType === "mouse") {
      togglePlayQuiet();
    } else {
      if (hudLayer.classList.contains("hud-visible")) hideHud();
      else showHud(true);
    }
  });

  video.addEventListener("pointercancel", () => {
    videoPointerDown = null;
  });

  video.addEventListener("dblclick", () => {
    if (state.lastPointerType === "mouse") {
      toggleFullscreen();
    }
  });

  // Keep HUD alive while interacting with buttons inside HUD
  hudLayer.addEventListener("pointerdown", (e) => {
    state.lastPointerType = e.pointerType || state.lastPointerType;
    if (e.target.closest(".hud-top, .hud-bottom") && !e.target.closest("#seekWrap")) {
      showHud(true);
    }
  });

  // --------------------------------------------------------------------------
  // Keyboard Shortcuts (Completely Distraction-Free — ZERO HUD Popups!)
  // --------------------------------------------------------------------------
  document.addEventListener("keydown", (e) => {
    if (!state.currentVideo) {
      if (e.key === "Escape" && watchlistCtrl.isModalOpen()) {
        e.preventDefault();
        watchlistCtrl.closeModals();
      }
      return;
    }
    if (
      e.target &&
      (["INPUT", "TEXTAREA", "SELECT"].includes(e.target.tagName) || e.target.isContentEditable)
    ) {
      return;
    }

    switch (e.key) {
      case "ArrowLeft":
        e.preventDefault();
        seekRelativeQuiet(e.ctrlKey ? -60 : e.shiftKey ? -30 : -5);
        break;
      case "ArrowRight":
        e.preventDefault();
        seekRelativeQuiet(e.ctrlKey ? 60 : e.shiftKey ? 30 : 5);
        break;
      case " ":
      case "k":
      case "K":
        e.preventDefault();
        togglePlayQuiet();
        break;
      case "ArrowUp":
        e.preventDefault();
        adjustVolumeQuiet(0.05);
        break;
      case "ArrowDown":
        e.preventDefault();
        adjustVolumeQuiet(-0.05);
        break;
      case "m":
      case "M":
        e.preventDefault();
        video.muted = !video.muted;
        updateMuteIcon();
        showMiniOsd(video.muted ? "음소거" : `볼륨 ${Math.round(video.volume * 100)}%`);
        break;
      case "f":
      case "F":
        e.preventDefault();
        toggleFullscreen();
        break;
      case "[":
        e.preventDefault();
        cycleSpeedQuiet(-1);
        break;
      case "]":
        e.preventDefault();
        cycleSpeedQuiet(1);
        break;
      case "Home":
      case "0":
        e.preventDefault();
        if (seekToSafe(0) !== null) {
          showMiniOsd("처음부터 (00:00)");
          saveProgress(true);
        }
        break;
      case "Escape":
        if (!isFullscreenActive()) {
          e.preventDefault();
          closePlayer();
        }
        break;
    }
  });

  // --------------------------------------------------------------------------
  // HUD Controls
  // --------------------------------------------------------------------------
  $("#btnBack").addEventListener("click", () => closePlayer());
  $("#btnRestart").addEventListener("click", () => {
    if (seekToSafe(0) !== null) {
      showMiniOsd("처음부터 (00:00)");
      saveProgress(true);
    }
  });
  $("#btnPlayerDelete").addEventListener("click", () => {
    if (state.currentVideo) deleteVideoWithConfirm(state.currentVideo, true);
  });
  $("#btnPlayPause").addEventListener("click", () => {
    if (!state.currentVideo) return;
    if (video.paused || video.ended) startPlayback(activeLoadId);
    else video.pause();
  });
  $("#btnBack5").addEventListener("click", () => seekRelativeQuiet(-5));
  $("#btnFwd5").addEventListener("click", () => seekRelativeQuiet(5));
  $("#btnMute").addEventListener("click", () => {
    video.muted = !video.muted;
    updateMuteIcon();
  });
  $("#volSlider").addEventListener("input", (e) => {
    const val = Number(e.target.value);
    video.volume = val;
    video.muted = val === 0;
    state.prefs.volume = val;
    updateMuteIcon();
    scheduleVolumeSave(val);
  });
  $("#btnSpeed").addEventListener("click", () => cycleSpeedQuiet(1));
  $("#btnFullscreen").addEventListener("click", toggleFullscreen);

  // --------------------------------------------------------------------------
  // Unified Mouse Hover + Mouse Drag + Mobile/Tablet Touch Drag Seekbar
  // --------------------------------------------------------------------------
  seekWrap.addEventListener("pointerenter", (e) => {
    if (e.pointerType === "mouse") {
      state.lastPointerType = "mouse";
      showHud(false);
      showSeekPreviewAt(e.clientX);
    }
  });

  seekWrap.addEventListener("pointermove", (e) => {
    if (state.isSeekingBar) {
      e.preventDefault();
      dragTargetSec = showSeekPreviewAt(e.clientX);
      updateTimeUi();
    } else if (e.pointerType === "mouse") {
      showHud(false);
      showSeekPreviewAt(e.clientX);
    }
  });

  seekWrap.addEventListener("pointerleave", (e) => {
    if (!state.isSeekingBar && e.pointerType === "mouse") {
      hideSeekPreview();
      showHud(true);
    }
  });

  seekWrap.addEventListener("pointerdown", (e) => {
    if (e.pointerType === "mouse" && e.button !== 0) return;
    state.lastPointerType = e.pointerType || "mouse";
    e.preventDefault();
    state.isSeekingBar = true;
    invalidateSeekRect();
    seekWrap.classList.add("dragging");
    seekWrap.setPointerCapture?.(e.pointerId);
    showHud(false);
    dragTargetSec = showSeekPreviewAt(e.clientX);
    updateTimeUi();
  });

  function finishSeekDrag(e) {
    if (!state.isSeekingBar) return;
    state.isSeekingBar = false;
    invalidateSeekRect();
    seekWrap.classList.remove("dragging");
    try { seekWrap.releasePointerCapture?.(e.pointerId); } catch {}
    if (e.type !== "pointercancel" && seekToSafe(dragTargetSec) !== null) {
      saveProgress(true);
    }
    if (e.pointerType !== "mouse") {
      hideSeekPreview();
    }
    updateTimeUi();
    showHud(true);
  }

  seekWrap.addEventListener("pointerup", finishSeekDrag);
  seekWrap.addEventListener("pointercancel", finishSeekDrag);

  // Archive Controls
  $("#searchInput").addEventListener("input", (e) => {
    state.search = e.target.value;
    if (searchTimer) clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      searchTimer = null;
      renderGrid();
    }, 150);
  });
  $("#sortSelect").addEventListener("change", (e) => {
    state.sort = e.target.value;
    renderGrid();
  });
  $("#btnRefresh").addEventListener("click", loadLibrary);

  // --------------------------------------------------------------------------
  // Tab State & URL Hash Persistence
  // --------------------------------------------------------------------------
  function activateTab(tabName, { updateHistory = false, replaceHistory = false } = {}) {
    const next = VALID_TABS.includes(tabName) ? tabName : DEFAULT_TAB;
    state.activeTab = next;

    document.querySelectorAll(".media-nav-tab").forEach((btn) => {
      const active = btn.dataset.mediaTab === next;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    });

    const archPanel = $("#mediaTabArchive");
    const wlPanel = $("#mediaTabWatchlist");
    if (archPanel) {
      archPanel.classList.toggle("active", next === "archive");
      archPanel.classList.toggle("hidden", next !== "archive");
    }
    if (wlPanel) {
      wlPanel.classList.toggle("active", next === "watchlist");
      wlPanel.classList.toggle("hidden", next !== "watchlist");
    }

    const archCtrl = $("#archiveControls");
    if (archCtrl) {
      archCtrl.classList.toggle("hidden", next !== "archive");
    }

    if (updateHistory) {
      const targetHash = buildTabHash(next);
      if (replaceHistory) {
        history.replaceState({ mediaTab: next }, "", targetHash);
      } else if (window.location.hash !== targetHash) {
        history.pushState({ mediaTab: next }, "", targetHash);
      }
    }
  }

  document.querySelectorAll(".media-nav-tab").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const nextTab = btn.dataset.mediaTab;
      if (!VALID_TABS.includes(nextTab) || nextTab === state.activeTab) return;
      if (state.currentVideo) {
        const hadHist = playerHistoryPushed;
        await closePlayer({ save: true, rerender: true, fromPopstate: true });
        activateTab(nextTab, { updateHistory: true, replaceHistory: hadHist });
        return;
      }
      activateTab(nextTab, { updateHistory: true });
    });
  });

  // --------------------------------------------------------------------------
  // Shared Watchlist Controller & Smart Local Playback
  // --------------------------------------------------------------------------
  function showMediaWlToast(msg, type = "ok", durationMs = 3600) {
    const stack = $("#mediaToastStack");
    if (!stack) {
      showToast(msg, { error: type === "err", ms: durationMs });
      return;
    }
    const el = document.createElement("div");
    el.className = `wl-toast ${type}`;
    el.textContent = msg;
    stack.appendChild(el);
    setTimeout(() => {
      el.style.opacity = "0";
      el.style.transition = "opacity 0.25s";
      setTimeout(() => el.remove(), 260);
    }, durationMs);
  }

  async function handleWatchlistOpenLocal(item) {
    if (!item || !item.url) return;
    try {
      const res = await fetch("/api/watchlist/resolve-media", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: item.url }),
      });
      const data = await res.json().catch(() => ({}));
      if (res.ok && data.streamable && data.video) {
        const idx = state.videos.findIndex((x) => x.id === data.video.id);
        let videoObj = data.video;
        if (idx >= 0) {
          videoObj = { ...state.videos[idx], ...data.video };
          state.videos[idx] = videoObj;
        } else {
          state.videos.unshift(videoObj);
        }
        openPlayer(videoObj);
        return;
      }
    } catch {
      // Fall through to PC default app fallback
    }

    try {
      const res = await fetch("/api/watchlist/open-local", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: item.url }),
      });
      const errData = await res.json().catch(() => ({}));
      if (res.ok) {
        showMediaWlToast("내장 스트리밍으로 재생할 수 없는 파일이어서 PC 기본 앱으로 열었습니다.", "warn");
      } else {
        showMediaWlToast(
          errData.error || "내장 스트리밍으로 재생할 수 없고 PC 기본 앱으로도 열 수 없습니다.",
          "err"
        );
      }
    } catch {
      showMediaWlToast("내장 스트리밍으로 재생할 수 없고 PC 기본 앱으로도 열 수 없습니다.", "err");
    }
  }

  const watchlistCtrl = createWatchlistController({
    mountEl: $("#mediaWatchlistMount"),
    modalMountEl: document.body,
    toastStackEl: $("#mediaToastStack"),
    getExtraStreamers: () => (state.streamers || []).map((s) => s.name || s.id).filter(Boolean),
    isActive: () => state.activeTab === "watchlist" && !state.currentVideo,
    isBlocked: () => Boolean(state.currentVideo),
    onOpenLocal: handleWatchlistOpenLocal,
    emptyHint: "위 입력창에 YouTube · Patreon · 녹화 파일 경로를 붙여넣어 볼 영상을 추가해 보세요.",
    waitForInitialData: true,
    cacheKey: "srjs_wl_cache_v1",
  });

  async function loadWatchlist() {
    try {
      const res = await fetch("/api/watchlist");
      if (!res.ok) return;
      const data = await res.json();
      watchlistCtrl.setData(data);
    } catch {
      // SSE snapshot will populate once connected
    }
  }

  // --------------------------------------------------------------------------
  // Real-Time Bidirectional SSE Sync (/api/events)
  // --------------------------------------------------------------------------
  function parseSseJson(e) {
    try {
      return JSON.parse(e.data);
    } catch {
      return null;
    }
  }

  function scheduleLibraryRefresh() {
    if (libraryRefreshTimer) clearTimeout(libraryRefreshTimer);
    libraryRefreshTimer = setTimeout(() => {
      libraryRefreshTimer = null;
      loadLibrary();
    }, 400);
  }

  function clearSseReconnectTimer() {
    if (sseReconnectTimer) {
      clearTimeout(sseReconnectTimer);
      sseReconnectTimer = null;
    }
  }

  function closeSseSource() {
    if (sseSource) {
      try { sseSource.close(); } catch {}
      sseSource = null;
    }
  }

  function cleanupSSE() {
    clearSseReconnectTimer();
    closeSseSource();
  }

  function scheduleSseReconnect() {
    clearSseReconnectTimer();
    if (document.hidden) return;
    const delay = Math.min(SSE_BACKOFF_MAX_MS, SSE_BACKOFF_INITIAL_MS * (2 ** sseReconnectAttempt));
    sseReconnectAttempt = Math.min(sseReconnectAttempt + 1, 10);
    sseReconnectTimer = setTimeout(() => {
      sseReconnectTimer = null;
      if (!document.hidden) connectSSE();
    }, delay);
  }

  function connectSSE() {
    clearSseReconnectTimer();
    closeSseSource();

    sseSource = new EventSource("/api/events");
    sseSource.onopen = () => {
      sseReconnectAttempt = 0;
      sseOffline = false;
    };
    sseSource.onerror = () => {
      sseOffline = true;
      closeSseSource();
      if (!document.hidden) scheduleSseReconnect();
    };

    sseSource.addEventListener("watchlist_snapshot", (e) => {
      const d = parseSseJson(e);
      if (d) watchlistCtrl.setData(d);
    });

    sseSource.addEventListener("watchlist_update", (e) => {
      const d = parseSseJson(e);
      if (d) watchlistCtrl.setData(d);
    });

    sseSource.addEventListener("library_changed", scheduleLibraryRefresh);
  }

  // --------------------------------------------------------------------------
  // Navigation & Lifecycle
  // --------------------------------------------------------------------------
  window.addEventListener("popstate", (e) => {
    if (state.currentVideo && !(e.state && e.state.mediaPlayerOpen)) {
      closePlayer({ fromPopstate: true });
      const nextTab = readTabFromHash(VALID_TABS, DEFAULT_TAB);
      if (nextTab !== state.activeTab) {
        activateTab(nextTab, { updateHistory: false });
      }
      return;
    }
    if (!state.currentVideo && e.state && e.state.mediaPlayerOpen) {
      const nextTab = readTabFromHash(VALID_TABS, DEFAULT_TAB);
      history.replaceState({ mediaTab: nextTab }, "", window.location.href);
      activateTab(nextTab, { updateHistory: false });
      return;
    }
    const nextTab = readTabFromHash(VALID_TABS, DEFAULT_TAB);
    activateTab(nextTab, { updateHistory: false });
  });

  window.addEventListener("hashchange", () => {
    const nextTab = readTabFromHash(VALID_TABS, DEFAULT_TAB);
    if (state.currentVideo) {
      closePlayer({ fromPopstate: true });
    }
    activateTab(nextTab, { updateHistory: false });
  });

  window.addEventListener("pagehide", () => {
    saveProgress(true, true);
    cleanupSSE();
  });

  document.addEventListener("visibilitychange", () => {
    if (document.hidden) {
      saveProgress(true, true);
      clearSseReconnectTimer();
      return;
    }
    if (sseOffline || !sseSource || sseSource.readyState === EventSource.CLOSED) {
      sseReconnectAttempt = 0;
      clearSseReconnectTimer();
      connectSSE();
    }
  });

  const initialTab = readTabFromHash(VALID_TABS, DEFAULT_TAB);
  activateTab(initialTab, { updateHistory: false });
  document.documentElement.setAttribute("data-media-tab-ready", "1");
  history.replaceState({ mediaTab: initialTab }, "", window.location.href);

  loadLibrary();
  loadWatchlist();
  connectSSE();
