/* ==========================================================================
   Server Video Archive & Distraction-Free Streaming Player
   - Instant auto-resume to last watched position when opening any video
   - Zero "watched" badges or watched/unwatched separation
   - PC keyboard arrows (←/→) seek WITHOUT popping up top/center/bottom HUD!
   ========================================================================== */

(() => {
  "use strict";

  const $ = (s) => document.querySelector(s);
  const SPEEDS = [1.0, 1.25, 1.5, 1.75, 2.0];

  const state = {
    videos: [],
    streamers: [],
    prefs: { playbackRate: 1.0, volume: 1.0 },
    streamerFilter: "all",
    search: "",
    sort: "newest",
    currentVideo: null,
    isSeekingBar: false,
  };

  let hudTimer = null;
  let osdTimer = null;
  let lastProgressSave = 0;
  let pendingResumePos = 0;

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

  // --------------------------------------------------------------------------
  // Archive Fetching & Rendering (No "watched" badges, uniform list)
  // --------------------------------------------------------------------------
  async function loadLibrary() {
    try {
      const res = await fetch("/api/library");
      const data = await res.json();
      state.videos = data.videos || [];
      state.streamers = data.streamers || [];
      state.prefs = { playbackRate: 1.0, volume: 1.0, ...(data.prefs || {}) };
      $("#statsPill").textContent = `${data.total_videos || 0}개 · ${formatBytes(data.total_bytes || 0)}`;
      renderChips();
      renderGrid();
    } catch {
      $("#statsPill").textContent = "불러오기 실패";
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
                <span>${esc(formatBytes(v.size_bytes))}</span>
              </div>
            </div>
          </article>`;
      })
      .join("");

    grid.querySelectorAll(".video-card").forEach((card) => {
      card.addEventListener("click", () => {
        const found = state.videos.find((x) => x.id === card.dataset.vid);
        if (found) openPlayer(found);
      });
    });
  }

  // --------------------------------------------------------------------------
  // Distraction-Free Player & Instant Resume
  // --------------------------------------------------------------------------
  const video = $("#videoEl");
  const playerView = $("#playerView");
  const playerStage = $("#playerStage");
  const hudLayer = $("#hudLayer");
  const miniOsd = $("#miniOsd");
  const seekBar = $("#seekBar");
  const spinner = $("#loadingSpinner");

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
    if (autoHide && !video.paused) {
      hudTimer = setTimeout(hideHud, 1600);
    }
  }

  function hideHud() {
    if (hudTimer) clearTimeout(hudTimer);
    hudLayer.classList.remove("hud-visible");
    if (!video.paused) {
      playerStage.classList.add("cursor-hidden");
    }
  }

  function saveProgress(force = false, useBeacon = false) {
    const cur = state.currentVideo;
    if (!cur) return;
    const now = Date.now();
    if (!force && now - lastProgressSave < 4500) return;
    const pos = Number(video.currentTime || 0);
    const dur = Number(video.duration || cur.duration || 0);
    if (!isFinite(pos) || pos < 0) return;
    lastProgressSave = now;
    cur.position = pos;
    if (dur > 0) cur.duration = dur;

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

  function openPlayer(v) {
    state.currentVideo = v;
    $("#playerTitle").textContent = v.title;
    $("#playerMeta").textContent = `${v.streamer_name} · ${v.date} · ${formatBytes(v.size_bytes)}`;

    // Resume directly to saved position if user had watched this file before
    pendingResumePos = v.position >= 3 && (!v.duration || v.position < v.duration - 5) ? v.position : 0;

    playerView.classList.remove("hidden");
    playerView.setAttribute("aria-hidden", "false");
    document.body.style.overflow = "hidden";
    spinner.classList.remove("hidden");

    video.src = v.stream_url;
    video.playbackRate = Number(state.prefs.playbackRate || 1.0);
    video.volume = Math.min(1, Math.max(0, Number(state.prefs.volume ?? 1.0)));
    $("#btnSpeed").textContent = `${video.playbackRate.toFixed(2).replace(/\.00$/, ".0")}x`;
    $("#volSlider").value = String(video.volume);
    updateMuteIcon();

    hideHud();
    video.play().catch(() => {
      showHud(false);
    });
  }

  function closePlayer() {
    saveProgress(true, false);
    if (document.fullscreenElement) {
      document.exitFullscreen().catch(() => {});
    }
    video.pause();
    video.removeAttribute("src");
    video.load();
    state.currentVideo = null;
    playerView.classList.add("hidden");
    playerView.setAttribute("aria-hidden", "true");
    document.body.style.overflow = "";
    renderGrid();
  }

  function seekRelativeQuiet(deltaSec) {
    if (!state.currentVideo || !isFinite(video.duration)) return;
    const target = Math.max(0, Math.min(video.duration, video.currentTime + deltaSec));
    video.currentTime = target;
    updateTimeUi();
    // STRICTLY NO HUD POPUP! Only ultra-minimal corner OSD
    const sign = deltaSec > 0 ? "+" : "";
    showMiniOsd(`${sign}${deltaSec}초 · ${formatTime(target)}`);
    saveProgress(true);
  }

  function togglePlayQuiet() {
    if (!state.currentVideo) return;
    if (video.paused) {
      video.play().catch(() => {});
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
    video.playbackRate = rate;
    state.prefs.playbackRate = rate;
    const lbl = `${rate.toFixed(2).replace(/\.00$/, ".0")}x`;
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
  }

  function updateMuteIcon() {
    $("#btnMute").textContent = video.muted || video.volume === 0 ? "🔇" : "🔊";
  }

  function updateTimeUi() {
    const cur = Number(video.currentTime || 0);
    const dur = Number(video.duration || 0);
    $("#timeCur").textContent = formatTime(cur);
    $("#timeDur").textContent = formatTime(dur);
    if (!state.isSeekingBar && dur > 0) {
      seekBar.value = String(Math.round((cur / dur) * 1000));
    }
  }

  function toggleFullscreen() {
    if (!document.fullscreenElement) {
      playerStage.requestFullscreen?.().catch(() => {});
    } else {
      document.exitFullscreen?.().catch(() => {});
    }
  }

  // --------------------------------------------------------------------------
  // Video & Input Events
  // --------------------------------------------------------------------------
  video.addEventListener("loadedmetadata", () => {
    spinner.classList.add("hidden");
    if (pendingResumePos > 0 && isFinite(video.duration) && pendingResumePos < video.duration - 2) {
      video.currentTime = pendingResumePos;
      showMiniOsd(`${formatTime(pendingResumePos)}에서 이어서 재생`, 1400);
      pendingResumePos = 0;
    }
    updateTimeUi();
  });

  video.addEventListener("waiting", () => spinner.classList.remove("hidden"));
  video.addEventListener("playing", () => {
    spinner.classList.add("hidden");
    $("#btnPlayPause").textContent = "일시정지";
  });
  video.addEventListener("pause", () => {
    $("#btnPlayPause").textContent = "재생";
    saveProgress(true);
  });
  video.addEventListener("timeupdate", () => {
    updateTimeUi();
    saveProgress(false);
  });
  video.addEventListener("seeked", () => saveProgress(false));

  // Mouse interaction reveals HUD; keyboard NEVER reveals HUD
  let lastMouseMove = 0;
  playerStage.addEventListener("mousemove", (e) => {
    if (e.movementX === 0 && e.movementY === 0) return;
    const now = Date.now();
    if (now - lastMouseMove < 60) return;
    lastMouseMove = now;
    showHud(true);
  });
  playerStage.addEventListener("mouseleave", () => {
    if (!video.paused) hideHud();
  });

  // Clicking directly on video toggles play/pause (or HUD on touch)
  video.addEventListener("click", () => {
    if (window.matchMedia("(pointer: coarse)").matches) {
      if (hudLayer.classList.contains("hud-visible")) hideHud();
      else showHud(true);
    } else {
      togglePlayQuiet();
    }
  });
  video.addEventListener("dblclick", toggleFullscreen);

  // Keyboard shortcuts (completely distraction-free — ZERO HUD popups!)
  document.addEventListener("keydown", (e) => {
    if (!state.currentVideo) return;
    if (e.target && ["INPUT", "TEXTAREA", "SELECT"].includes(e.target.tagName)) return;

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
        video.currentTime = 0;
        showMiniOsd("처음부터 (00:00)");
        saveProgress(true);
        break;
      case "Escape":
        if (!document.fullscreenElement) {
          e.preventDefault();
          closePlayer();
        }
        break;
    }
  });

  // HUD Controls
  $("#btnBack").addEventListener("click", closePlayer);
  $("#btnRestart").addEventListener("click", () => {
    video.currentTime = 0;
    showMiniOsd("처음부터 (00:00)");
    saveProgress(true);
  });
  $("#btnPlayPause").addEventListener("click", () => {
    if (video.paused) video.play().catch(() => {});
    else video.pause();
  });
  $("#btnBack5").addEventListener("click", () => seekRelativeQuiet(-5));
  $("#btnFwd5").addEventListener("click", () => seekRelativeQuiet(5));
  $("#btnMute").addEventListener("click", () => {
    video.muted = !video.muted;
    updateMuteIcon();
  });
  $("#volSlider").addEventListener("input", (e) => {
    video.volume = Number(e.target.value);
    video.muted = video.volume === 0;
    updateMuteIcon();
  });
  $("#btnSpeed").addEventListener("click", () => cycleSpeedQuiet(1));
  $("#btnFullscreen").addEventListener("click", toggleFullscreen);

  seekBar.addEventListener("input", () => {
    state.isSeekingBar = true;
    if (isFinite(video.duration) && video.duration > 0) {
      $("#timeCur").textContent = formatTime((Number(seekBar.value) / 1000) * video.duration);
    }
  });
  seekBar.addEventListener("change", () => {
    if (isFinite(video.duration) && video.duration > 0) {
      video.currentTime = (Number(seekBar.value) / 1000) * video.duration;
      saveProgress(true);
    }
    state.isSeekingBar = false;
  });

  // Archive Controls
  $("#searchInput").addEventListener("input", (e) => {
    state.search = e.target.value;
    renderGrid();
  });
  $("#sortSelect").addEventListener("change", (e) => {
    state.sort = e.target.value;
    renderGrid();
  });
  $("#btnRefresh").addEventListener("click", loadLibrary);

  window.addEventListener("pagehide", () => saveProgress(true, true));
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) saveProgress(true, true);
  });

  loadLibrary();
})();
