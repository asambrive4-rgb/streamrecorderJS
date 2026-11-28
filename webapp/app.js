/* ==========================================================================
   streamrecorderJS Unified WebApp — Client Controller
   Optimized for 960px Half-Screen Desktop + Server Status/Address Popover
   ========================================================================== */

(() => {
  "use strict";

  const PROFILE_COLORS = [
    "#3182F6", "#00C471", "#7B61FF", "#F04452",
    "#FF8A00", "#00A8C6", "#E04F9E", "#5C6BC0",
  ];

  const state = {
    activeTab: "live",
    config: {},
    selectedStreamerId: "",
    streamers: [],
    recordings: [],
    logs: [],
    converter: { is_converting: false },
    vodCards: [],
    vodJobs: [],
    mediaServer: null,
    recorderServer: { url: window.location.origin },
    disk: null,
    tools: {},
    library: null,
    libStreamerFilter: "all",
    libTypeFilter: "all",
    libSearch: "",
    libSelectedPaths: new Set(),
    modalColor: PROFILE_COLORS[0],
  };

  let eventSource = null;
  let libRefreshTimer = null;
  let reconnectTimer = null;
  let lastRecIdsKey = "";

  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));

  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function formatBytes(bytes) {
    const b = Number(bytes) || 0;
    if (b < 1024) return `${b} B`;
    if (b < 1024 ** 2) return `${(b / 1024).toFixed(1)} KB`;
    if (b < 1024 ** 3) return `${(b / (1024 ** 2)).toFixed(1)} MB`;
    return `${(b / (1024 ** 3)).toFixed(2)} GB`;
  }

  function formatSpeed(bps) {
    const v = Number(bps) || 0;
    if (v <= 0) return "";
    if (v < 1024 * 1024) return `${(v / 1024).toFixed(0)} KB/s`;
    return `${(v / (1024 * 1024)).toFixed(1)} MB/s`;
  }

  function formatDuration(sec) {
    const s = Math.max(0, Math.round(Number(sec) || 0));
    if (!s) return "-";
    const h = Math.floor(s / 3600);
    const m = Math.floor((s % 3600) / 60);
    if (h > 0) return `${h}시간 ${m}분`;
    return `${Math.max(1, m)}분`;
  }

  function formatLocalDate(isoStr) {
    if (!isoStr) return "날짜 미상";
    try {
      const d = new Date(isoStr);
      if (isNaN(d.getTime())) return isoStr;
      return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
    } catch {
      return isoStr;
    }
  }

  function showToast(msg, type = "ok") {
    const stack = $("#toastStack");
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.textContent = msg;
    stack.appendChild(el);
    setTimeout(() => {
      el.style.opacity = "0";
      el.style.transition = "opacity 0.25s";
      setTimeout(() => el.remove(), 260);
    }, 3000);
  }

  async function copyText(text) {
    try {
      await navigator.clipboard.writeText(text);
      showToast(`복사됨: ${text}`);
    } catch {
      showToast("복사에 실패했습니다.", "err");
    }
  }

  async function api(path, opts = {}) {
    const res = await fetch(path, {
      headers: { "Content-Type": "application/json" },
      ...opts,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const err = new Error(data.error || `요청 실패 (HTTP ${res.status})`);
      err.data = data;
      err.status = res.status;
      throw err;
    }
    return data;
  }

  // --------------------------------------------------------------------------
  // Theme Management
  // --------------------------------------------------------------------------
  function applyTheme(mode) {
    const m = mode || "Dark";
    let resolved = "dark";
    if (m === "Light") resolved = "light";
    else if (m === "System") resolved = window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", resolved);
    $("#themeToggleLabel").textContent = resolved === "dark" ? "다크" : "라이트";
  }

  async function toggleQuickTheme() {
    const cur = document.documentElement.getAttribute("data-theme") || "dark";
    const nextMode = cur === "dark" ? "Light" : "Dark";
    applyTheme(nextMode);
    try {
      await api("/api/settings", { method: "POST", body: JSON.stringify({ theme_mode: nextMode }) });
    } catch (e) {
      showToast(e.message, "err");
    }
  }

  // --------------------------------------------------------------------------
  // Server Status & Address Manager (Popover + Settings Card)
  // --------------------------------------------------------------------------
  function renderServerStatus() {
    const ms = state.mediaServer || { running: false, port: 8766, pc_url: "http://127.0.0.1:8766", lan_urls: [], autostart: false };
    const recUrl = (state.recorderServer && state.recorderServer.url) || window.location.origin;

    // Topbar pill
    const pill = $("#btnServerMenu");
    pill.classList.toggle("media-on", Boolean(ms.running));
    $("#serverPillText").textContent = ms.running ? `서버 :${ms.port}` : "서버";

    // Popover details
    $("#popRecUrl").textContent = recUrl;
    const popStatus = $("#popMediaStatus");
    popStatus.className = `status-pill ${ms.running ? "green" : "gray"}`;
    popStatus.textContent = ms.running ? `실행 중 (:${ms.port})` : "중지됨";

    const btnToggle = $("#btnPopMediaToggle");
    btnToggle.textContent = ms.running ? "서버 끄기" : "서버 켜기";
    btnToggle.className = `btn ${ms.running ? "btn-danger-outline" : "btn-primary"} btn-xs`;

    const linkOpen = $("#linkPopMediaOpen");
    if (ms.running) {
      linkOpen.href = ms.pc_url;
      linkOpen.classList.remove("hidden");
    } else {
      linkOpen.classList.add("hidden");
    }

    $("#chkPopMediaAuto").checked = Boolean(ms.autostart);

    // Fixed addresses only: Hotspot (192.168.137.1:8766) + PC (127.0.0.1:8766)
    const rows = [
      { tag: "핫스팟", url: ms.hotspot_url || `http://192.168.137.1:${ms.port}` },
      { tag: "PC", url: ms.pc_url || `http://127.0.0.1:${ms.port}` },
    ];

    const listHtml = rows
      .map(
        (r) => `
        <div class="pop-url-row">
          <div style="display:flex;align-items:center;min-width:0;flex:1;">
            <span class="pop-url-tag">${esc(r.tag)}</span>
            <code class="mono">${esc(r.url)}</code>
          </div>
          <button class="btn btn-ghost btn-xs" data-copy-url="${esc(r.url)}" type="button">복사</button>
        </div>`
      )
      .join("");

    const popUrls = $("#popMediaUrls");
    popUrls.innerHTML = ms.running
      ? listHtml
      : `<div class="muted-text">서버를 켜면 PC·태블릿 접속 주소가 활성화됩니다.</div>`;
    popUrls.querySelectorAll("[data-copy-url]").forEach((b) =>
      b.addEventListener("click", () => copyText(b.dataset.copyUrl))
    );

    // Settings Tab Server Card sync
    const setBadge = $("#setMediaBadge");
    setBadge.className = `status-pill ${ms.running ? "green" : "gray"}`;
    setBadge.textContent = ms.running ? `실행 중 (:${ms.port})` : "중지됨";
    const btnSetToggle = $("#btnSetMediaToggle");
    btnSetToggle.textContent = ms.running ? "서버 끄기" : "서버 켜기";
    btnSetToggle.className = `btn ${ms.running ? "btn-danger-outline" : "btn-primary"} btn-xs`;
    $("#setMediaAutostart").checked = Boolean(ms.autostart);

    const setAddr = $("#setServerAddressList");
    const addrRows = [
      { label: "통합 레코더 (PC)", url: recUrl, active: true },
      ...rows.map((r) => ({ label: `영상 보관함 (${r.tag})`, url: r.url, active: ms.running })),
    ];
    setAddr.innerHTML = addrRows
      .map(
        (a) => `
        <div class="diag-item">
          <div style="min-width:0;flex:1;">
            <strong>${esc(a.label)}</strong>
            <div class="mono muted-text" style="overflow:hidden;text-overflow:ellipsis;">${esc(a.url)}</div>
          </div>
          <div class="btn-row">
            ${a.active ? `<button class="btn btn-ghost btn-xs" data-copy-url="${esc(a.url)}" type="button">복사</button>` : `<span class="muted-text">꺼짐</span>`}
          </div>
        </div>`
      )
      .join("");
    setAddr.querySelectorAll("[data-copy-url]").forEach((b) =>
      b.addEventListener("click", () => copyText(b.dataset.copyUrl))
    );
  }

  async function toggleMediaServer() {
    const running = Boolean(state.mediaServer && state.mediaServer.running);
    try {
      const res = await api(running ? "/api/media-server/stop" : "/api/media-server/start", { method: "POST" });
      state.mediaServer = res;
      renderServerStatus();
      showToast(res.running ? `영상 스트리밍 서버 시작됨 (${res.primary_url})` : "영상 스트리밍 서버를 중지했습니다.");
    } catch (e) {
      showToast(e.message, "err");
    }
  }

  async function setMediaAutostart(enabled) {
    try {
      const res = await api("/api/media-server/autostart", {
        method: "POST",
        body: JSON.stringify({ enabled }),
      });
      state.mediaServer = res;
      renderServerStatus();
      showToast(enabled ? "앱 실행 시 영상 서버가 자동 시작됩니다." : "영상 서버 자동 시작을 껐습니다.");
    } catch (e) {
      showToast(e.message, "err");
    }
  }

  // --------------------------------------------------------------------------
  // Navigation & Global Status Pills
  // --------------------------------------------------------------------------
  function switchTab(tabName) {
    state.activeTab = tabName;
    $$(".nav-tab").forEach((btn) => {
      const active = btn.dataset.tab === tabName;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    });
    $$(".tab-panel").forEach((sec) => {
      sec.classList.toggle("active", sec.id === `tab-${tabName}`);
    });
    if (tabName === "library") fetchLibrary();
  }

  function renderGlobalStatus() {
    const recCount = state.recordings.length;
    const activeVodJobs = state.vodJobs.filter((j) =>
      ["queued", "preparing", "downloading", "muxing"].includes(j.status)
    );
    const convActive = Boolean(state.converter && state.converter.is_converting);

    $("#badgeTabLive").textContent = String(recCount);
    $("#badgeTabLive").classList.toggle("hidden", recCount === 0);

    $("#badgeTabVod").textContent = String(activeVodJobs.length);
    $("#badgeTabVod").classList.toggle("hidden", activeVodJobs.length === 0);

    const bLib = $("#badgeTabLib");
    if (convActive) {
      bLib.textContent = `${Math.round(state.converter.progress || 0)}%`;
      bLib.classList.remove("hidden");
    } else {
      bLib.classList.add("hidden");
    }
  }

  function renderToolWarnings() {
    const banner = $("#toolWarningBanner");
    const missing = [];
    if (state.tools && !state.tools.streamlink) missing.push("Streamlink");
    if (state.tools && !state.tools.ffmpeg) missing.push("FFmpeg");
    if (missing.length > 0) {
      banner.textContent = `감지되지 않은 필수 도구: ${missing.join(", ")}`;
      banner.classList.remove("hidden");
    } else {
      banner.classList.add("hidden");
    }
  }

  // --------------------------------------------------------------------------
  // TAB 1: Live Recording (Half-Screen Optimized)
  // --------------------------------------------------------------------------
  function getRecordingMap() {
    const map = {};
    for (const s of state.recordings) map[s.streamer_id] = s;
    return map;
  }

  function renderStreamers() {
    const listEl = $("#streamerList");
    const recMap = getRecordingMap();
    const liveCount = state.streamers.filter((s) => s.is_live === true).length;
    $("#streamerCountSub").textContent = liveCount > 0 ? `${state.streamers.length} · LIVE ${liveCount}` : String(state.streamers.length);

    if (!state.streamers.length) {
      listEl.innerHTML = `<div class="empty-block"><p class="empty-title">스트리머 없음</p><p class="empty-sub">+ 추가 버튼으로 등록</p></div>`;
      renderHeroRecorder();
      renderSullyGnomeChips();
      return;
    }

    listEl.innerHTML = state.streamers
      .map((s) => {
        const selected = s.id === state.selectedStreamerId;
        const rec = recMap[s.id];
        const liveBadge = s.is_live === true
          ? `<span class="status-pill red">LIVE</span>`
          : s.is_live === false
          ? `<span class="status-pill gray">OFF</span>`
          : `<span class="status-pill gray">...</span>`;
        const quickCls = rec ? "active" : (s.is_live ? "live-ready" : "");
        const quickTitle = rec ? "녹화 종료" : "원클릭 녹화 시작";
        return `
          <div class="streamer-card ${selected ? "selected" : ""} ${rec ? "is-rec" : ""}" data-sid="${esc(s.id)}">
            <img class="avatar-sm" src="${esc(s.avatar_url)}" alt="" loading="lazy" />
            <div class="streamer-info">
              <div class="streamer-name-row">
                <span class="streamer-name">${esc(s.name)}</span>
                ${liveBadge}
              </div>
              <div class="streamer-sub">
                <span>${esc(s.last_broadcast_label ? `최근 ${s.last_broadcast_label}` : `@${s.id}`)}</span>
              </div>
            </div>
            <div class="streamer-card-actions">
              <button class="quick-rec-btn ${quickCls}" data-quick-rec="${esc(s.id)}" title="${quickTitle}" type="button">${rec ? "■" : "●"}</button>
              <span class="streamer-hover-btns">
                <button class="btn-icon" data-edit-sid="${esc(s.id)}" title="수정" type="button">✎</button>
                <button class="btn-icon" data-del-sid="${esc(s.id)}" title="삭제" type="button">✕</button>
              </span>
            </div>
          </div>`;
      })
      .join("");

    listEl.querySelectorAll(".streamer-card").forEach((card) => {
      card.addEventListener("click", (e) => {
        if (e.target.closest("[data-edit-sid]") || e.target.closest("[data-del-sid]") || e.target.closest("[data-quick-rec]")) return;
        selectStreamer(card.dataset.sid);
      });
    });
    listEl.querySelectorAll("[data-quick-rec]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const sid = btn.dataset.quickRec;
        if (getRecordingMap()[sid]) stopRecording(sid);
        else startRecording(sid);
      });
    });
    listEl.querySelectorAll("[data-edit-sid]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const found = state.streamers.find((x) => x.id === btn.dataset.editSid);
        if (found) openStreamerModal(found);
      });
    });
    listEl.querySelectorAll("[data-del-sid]").forEach((btn) => {
      btn.addEventListener("click", async (e) => {
        e.stopPropagation();
        const sid = btn.dataset.delSid;
        if (!confirm(`@${sid} 스트리머를 삭제할까요?\n(기존 녹화 파일은 보존됩니다.)`)) return;
        try {
          await api(`/api/streamers/${encodeURIComponent(sid)}`, { method: "DELETE" });
          showToast(`@${sid} 삭제 완료`);
        } catch (err) {
          showToast(err.message, "err");
        }
      });
    });

    renderHeroRecorder();
    renderSullyGnomeChips();
  }

  function renderHeroRecorder() {
    const emptyEl = $("#heroEmptyState");
    const contentEl = $("#heroContent");

    const streamer = state.streamers.find((s) => s.id === state.selectedStreamerId) || state.streamers[0];
    if (!streamer) {
      emptyEl.classList.remove("hidden");
      contentEl.classList.add("hidden");
      return;
    }
    emptyEl.classList.add("hidden");
    contentEl.classList.remove("hidden");

    const rec = getRecordingMap()[streamer.id];
    $("#heroAvatar").src = streamer.avatar_url;
    $("#heroName").textContent = streamer.name;
    $("#heroHandle").textContent = `@${streamer.id}`;

    const liveBadge = $("#heroLiveBadge");
    if (streamer.is_live === true) {
      liveBadge.className = "status-pill red";
      liveBadge.textContent = streamer.viewers ? `LIVE · ${streamer.viewers.toLocaleString()}` : "LIVE";
    } else if (streamer.is_live === false) {
      liveBadge.className = "status-pill gray";
      liveBadge.textContent = "OFFLINE";
    } else {
      liveBadge.className = "status-pill gray";
      liveBadge.textContent = "확인 중";
    }

    const heroCard = $("#heroRecorderCard");
    heroCard.classList.toggle("is-recording", Boolean(rec));
    $("#heroRecDot").classList.toggle("hidden", !rec);

    if (streamer.is_live && streamer.stream_title) {
      $("#heroStreamTitle").textContent = `${streamer.game ? `[${streamer.game}] ` : ""}${streamer.stream_title}`;
    } else if (streamer.last_broadcast_label) {
      $("#heroStreamTitle").textContent = `오프라인 · 최근 방송 ${streamer.last_broadcast_label}`;
    } else {
      $("#heroStreamTitle").textContent = "오프라인 · 지금 녹화를 켜두면 방송 시작을 자동 감지합니다.";
    }

    const btnRec = $("#btnRecordToggle");
    if (rec) {
      btnRec.className = "btn btn-danger btn-rec-fixed";
      btnRec.textContent = "안전 종료";
    } else {
      btnRec.className = "btn btn-primary btn-rec-fixed";
      btnRec.textContent = streamer.is_live ? "녹화 시작" : "녹화 대기";
    }
    $("#btnManualSplit").disabled = !(rec && rec.can_split);

    updateHeroMetricsOnly();

    // Small inline config chips
    const cfg = state.config || {};
    $("#configMiniChips").innerHTML = [
      `화질 ${cfg.quality || "best"}`,
      `분할 ${cfg.segment_duration || "01:00:00"}`,
      `프록시 ${cfg.use_adblock_proxy ? "ON" : "OFF"}`,
      `자동MP4 ${cfg.auto_convert_mp4 ? "ON" : "OFF"}`,
    ]
      .map((t) => `<span class="mini-chip">${esc(t)}</span>`)
      .join("");
  }

  function updateHeroMetricsOnly() {
    const streamer = state.streamers.find((s) => s.id === state.selectedStreamerId) || state.streamers[0];
    if (!streamer) return;
    const rec = getRecordingMap()[streamer.id];
    $("#heroRecorderCard").classList.toggle("is-recording", Boolean(rec));
    $("#heroRecDot").classList.toggle("hidden", !rec);
    $("#btnManualSplit").disabled = !(rec && rec.can_split);

    if (rec) {
      $("#metricElapsed").textContent = rec.elapsed_hms;
      $("#metricStateSub").textContent = rec.state === "recording"
        ? `● Part #${String(rec.part_number).padStart(2, "0")} 녹화 중`
        : `● 방송 대기 (Part #${String(rec.part_number).padStart(2, "0")})`;
      $("#metricSize").textContent = rec.current_file_size;
      $("#metricPartSub").textContent = rec.saved_parts_count > 0
        ? `완료 ${rec.saved_parts_count}파트 · 총 ${rec.total_session_size}`
        : (rec.current_file_name || "수신 대기");
    } else {
      $("#metricElapsed").textContent = "00:00:00";
      $("#metricStateSub").textContent = "대기 중";
      $("#metricSize").textContent = "0 B";
      $("#metricPartSub").textContent = "분할 대기";
    }

    // Update bottom multi-rec footer text in-place when 2+ concurrent recordings exist
    const stripEl = $("#activeRecordingsStrip");
    if (state.recordings.length >= 2) {
      stripEl.classList.remove("hidden");
      stripEl.innerHTML = `
        <div class="active-rec-items">
          <strong style="color:var(--red);font-size:12px;">● 동시 녹화 (${state.recordings.length})</strong>
          ${state.recordings
            .map(
              (r) => `
            <span class="active-rec-chip">
              <strong style="cursor:pointer" data-switch-rec="${esc(r.streamer_id)}">@${esc(r.streamer_id)}</strong>
              <span class="mono">${esc(r.elapsed_hms)} · ${esc(r.current_file_size)}</span>
              <button class="btn btn-danger btn-xs" data-stop-rec="${esc(r.streamer_id)}" type="button">종료</button>
            </span>`
            )
            .join("")}
        </div>`;
      stripEl.querySelectorAll("[data-switch-rec]").forEach((el) =>
        el.addEventListener("click", () => selectStreamer(el.dataset.switchRec))
      );
      stripEl.querySelectorAll("[data-stop-rec]").forEach((btn) =>
        btn.addEventListener("click", () => stopRecording(btn.dataset.stopRec))
      );
    } else {
      stripEl.classList.add("hidden");
    }
  }

  function renderLogs() {
    const box = $("#logViewer");
    if (!state.logs.length) {
      box.innerHTML = `<div class="muted-text">기록된 로그가 없습니다.</div>`;
      return;
    }
    box.innerHTML = state.logs
      .map((l) => `<div class="log-line"><span class="log-ts">[${esc(l.ts)}]</span>${esc(l.msg)}</div>`)
      .join("");
    box.scrollTop = box.scrollHeight;
  }

  function appendLogLine(entry) {
    state.logs.push(entry);
    if (state.logs.length > 300) state.logs.shift();
    const box = $("#logViewer");
    if (box.querySelector(".muted-text")) box.innerHTML = "";
    const row = document.createElement("div");
    row.className = "log-line";
    row.innerHTML = `<span class="log-ts">[${esc(entry.ts)}]</span>${esc(entry.msg)}`;
    box.appendChild(row);
    box.scrollTop = box.scrollHeight;
  }

  async function selectStreamer(sid) {
    state.selectedStreamerId = sid;
    renderStreamers();
    try {
      await api("/api/streamers/select", { method: "POST", body: JSON.stringify({ id: sid }) });
    } catch (e) {
      showToast(e.message, "err");
    }
  }

  async function startRecording(sid) {
    try {
      await api("/api/recording/start", { method: "POST", body: JSON.stringify({ streamer_id: sid }) });
      showToast(`@${sid} 녹화를 시작했습니다.`);
    } catch (e) {
      showToast(e.message, "err");
    }
  }

  async function stopRecording(sid) {
    try {
      await api("/api/recording/stop", { method: "POST", body: JSON.stringify({ streamer_id: sid }) });
      showToast(`@${sid} 녹화를 안전 종료합니다.`);
    } catch (e) {
      showToast(e.message, "err");
    }
  }

  // --------------------------------------------------------------------------
  // TAB 2: VOD Recovery (SullyGnome)
  // --------------------------------------------------------------------------
  function renderSullyGnomeChips() {
    const wrap = $("#sgStreamerChips");
    if (!state.streamers.length) {
      wrap.innerHTML = `<div class="muted-text">아래에 스트리머 ID를 입력해 여세요.</div>`;
      return;
    }
    wrap.innerHTML = state.streamers
      .map(
        (s) => `
        <button class="sg-streamer-btn" data-open-sg="${esc(s.id)}" type="button" title="SullyGnome 과거 방송 목록 열기">
          <span class="sg-streamer-left">
            <img src="${esc(s.avatar_url)}" alt="" />
            <span>${esc(s.name)}</span>
          </span>
          <span class="muted-text">목록 ↗</span>
        </button>`
      )
      .join("");
    wrap.querySelectorAll("[data-open-sg]").forEach((btn) =>
      btn.addEventListener("click", () => openSullyGnomeChannel(btn.dataset.openSg))
    );
  }

  function openSullyGnomeChannel(rawId) {
    const clean = (rawId || "").trim().replace(/^@/, "").toLowerCase();
    if (!/^[a-z0-9_]{2,25}$/.test(clean)) {
      showToast("올바른 트위치 스트리머 ID를 입력해 주세요.", "warn");
      return;
    }
    window.open(`https://sullygnome.com/channel/${encodeURIComponent(clean)}/streams`, "_blank", "noopener");
  }

  function renderDiskStatus() {
    const pill = $("#vodDiskPill");
    const warnBanner = $("#vodDiskWarnBanner");
    if (!state.disk) return;
    const freeGb = Number(state.disk.free_gb || 0);
    const drive = state.disk.drive || "";
    pill.textContent = `${drive} 여유 ${freeGb.toFixed(1)} GB`;
    const isLow = freeGb > 0 && freeGb < 30;
    pill.classList.toggle("warn", isLow);

    const specificWarn =
      state.vodJobs.find((j) => ["queued", "preparing", "downloading", "muxing"].includes(j.status) && j.disk_warning)?.disk_warning ||
      state.vodCards.find((c) => ["alive", "muted"].includes(c.status) && c.disk_warning)?.disk_warning;

    if (specificWarn) {
      warnBanner.textContent = specificWarn;
      warnBanner.classList.remove("hidden");
    } else if (isLow) {
      warnBanner.textContent = `주의: ${drive} 드라이브 여유 공간 ${freeGb.toFixed(1)} GB (대용량 VOD는 50GB 이상 권장)`;
      warnBanner.classList.remove("hidden");
    } else {
      warnBanner.classList.add("hidden");
    }
  }

  async function triggerVodAnalyze(rawText) {
    const text = (rawText || "").trim();
    if (!text) {
      showToast("SullyGnome 방송 링크를 붙여넣어 주세요.", "warn");
      return;
    }
    const autoEnqueue = $("#chkVodAutoEnqueue").checked;
    try {
      const res = await api("/api/vod/analyze", {
        method: "POST",
        body: JSON.stringify({ text, auto_enqueue: autoEnqueue }),
      });
      $("#vodLinksInput").value = "";
      showToast(`링크 ${res.accepted}건 판별 시작${autoEnqueue ? " (복구 가능 시 자동 다운로드)" : ""}`);
      if (res.invalid_lines && res.invalid_lines.length > 0) {
        showToast(`인식되지 않은 줄 ${res.invalid_lines.length}개 제외됨`, "warn");
      }
    } catch (e) {
      showToast(e.message, "err");
    }
  }

  function renderVodQueue() {
    const listEl = $("#vodQueueList");
    $("#vodQueueCount").textContent = String(state.vodJobs.length);
    const maxConc = (state.config && state.config.vod_max_concurrent) || 1;
    $("#vodQueueSub").textContent = `동시 ${maxConc}개 · 탭 닫아도 유지`;

    if (!state.vodJobs.length) {
      listEl.innerHTML = `<div class="empty-block"><p class="empty-title">진행 중인 VOD 다운로드 없음</p><p class="empty-sub">위 입력창에 SullyGnome 링크를 붙여넣으면 자동으로 시작됩니다.</p></div>`;
      return;
    }

    const badgeMap = {
      queued: ["gray", "대기 중"],
      preparing: ["blue", "플레이리스트 분석"],
      downloading: ["blue", "다운로드 중"],
      muxing: ["green", "MP4 병합 중"],
      completed: ["green", "완료"],
      failed: ["red", "실패"],
      cancelled: ["gray", "취소됨"],
    };

    listEl.innerHTML = state.vodJobs
      .map((j) => {
        const [bClass, bLabel] = badgeMap[j.status] || ["gray", j.status];
        const pct = Math.min(100, Math.max(0, Number(j.progress || 0)));
        const barColor = j.status === "completed" ? "green" : j.status === "failed" ? "red" : "";
        const spd = formatSpeed(j.speed_bps);
        const bytesTxt = j.status === "completed" && j.file_size_bytes
          ? formatBytes(j.file_size_bytes)
          : j.downloaded_bytes ? formatBytes(j.downloaded_bytes) : "";

        let actions = "";
        if (["queued", "preparing", "downloading", "muxing"].includes(j.status)) {
          actions += `<button class="btn btn-danger-outline btn-xs" data-vod-cancel="${esc(j.id)}" type="button">취소</button>`;
        }
        if (j.status === "failed" || j.status === "cancelled") {
          actions += `<button class="btn btn-secondary btn-xs" data-vod-retry="${esc(j.id)}" type="button">재시도</button>`;
          actions += `<button class="btn btn-ghost btn-xs" data-vod-del="${esc(j.id)}" type="button">제거</button>`;
        }
        if (j.status === "completed") {
          actions += `<button class="btn btn-primary btn-xs" data-vod-folder="${esc(j.id)}" type="button">폴더</button>`;
          actions += `<button class="btn btn-ghost btn-xs" data-vod-del="${esc(j.id)}" type="button">정리</button>`;
        }

        return `
          <div class="queue-item">
            <div class="queue-top">
              <div>
                <div class="queue-title">${esc(j.title)}</div>
                <div class="queue-meta">@${esc(j.streamer_login)} · ${esc(j.quality_label)}${j.started_at ? ` · ${esc(formatLocalDate(j.started_at))}` : ""}</div>
              </div>
              <div class="btn-row">
                <span class="status-pill ${bClass}">${bLabel}</span>
                ${actions}
              </div>
            </div>
            <div class="progress-bar-wrap"><div class="progress-bar-fill ${barColor}" style="width:${pct}%"></div></div>
            <div class="queue-bottom">
              <span>${esc(j.error ? `${j.phase_message}: ${j.error}` : j.phase_message)}</span>
              <span class="mono">${pct.toFixed(1)}%${spd ? ` · ${spd}` : ""}${bytesTxt ? ` · ${bytesTxt}` : ""}</span>
            </div>
            ${j.disk_warning ? `<div class="vod-card-reason warn" style="margin-top:6px">${esc(j.disk_warning)}</div>` : ""}
          </div>`;
      })
      .join("");

    listEl.querySelectorAll("[data-vod-cancel]").forEach((b) =>
      b.addEventListener("click", () => api(`/api/vod/downloads/${b.dataset.vodCancel}/cancel`, { method: "POST" }).catch((e) => showToast(e.message, "err")))
    );
    listEl.querySelectorAll("[data-vod-retry]").forEach((b) =>
      b.addEventListener("click", () => api(`/api/vod/downloads/${b.dataset.vodRetry}/retry`, { method: "POST" }).catch((e) => showToast(e.message, "err")))
    );
    listEl.querySelectorAll("[data-vod-del]").forEach((b) =>
      b.addEventListener("click", () => api(`/api/vod/downloads/${b.dataset.vodDel}`, { method: "DELETE" }).catch((e) => showToast(e.message, "err")))
    );
    listEl.querySelectorAll("[data-vod-folder]").forEach((b) =>
      b.addEventListener("click", () => api(`/api/vod/downloads/${b.dataset.vodFolder}/open-folder`, { method: "POST" }).catch((e) => showToast(e.message, "err")))
    );
  }

  function renderVodCards() {
    const grid = $("#vodCardsGrid");
    $("#vodCardCount").textContent = String(state.vodCards.length);

    if (!state.vodCards.length) {
      grid.innerHTML = `<div class="empty-block" style="grid-column:1/-1;"><p class="empty-title">판별된 링크 없음</p></div>`;
      return;
    }

    const statusBadge = {
      analyzing: ["blue", "판별 중..."],
      alive: ["green", "생존"],
      muted: ["amber", "음소거"],
      blocked_403: ["red", "접근 제한 (403)"],
      expired: ["gray", "만료 / 불가"],
    };

    grid.innerHTML = state.vodCards
      .map((c) => {
        const [sClass, sLabel] = statusBadge[c.status] || ["gray", c.status];
        const recoverable = (c.status === "alive" || c.status === "muted") && c.qualities && c.qualities.length > 0;
        const reasonClass = c.status === "blocked_403" ? "error" : c.status === "muted" ? "warn" : "";
        const linkedJob = state.vodJobs.find((j) => j.card_key === c.key);

        const qualityOpts = recoverable
          ? `<select class="select" data-card-quality="${esc(c.key)}">${c.qualities
              .map((q) => `<option value="${esc(q.id)}" ${q.id === c.default_quality ? "selected" : ""}>${esc(q.label)}</option>`)
              .join("")}</select>`
          : "";

        let btnHtml = "";
        if (c.status === "analyzing") btnHtml = `<button class="btn btn-ghost btn-xs" disabled type="button">분석 중</button>`;
        else if (!recoverable) btnHtml = `<button class="btn btn-ghost btn-xs" disabled type="button">다운로드 불가</button>`;
        else if (linkedJob && ["queued", "preparing", "downloading", "muxing"].includes(linkedJob.status)) {
          btnHtml = `<button class="btn btn-secondary btn-xs" data-card-dl="${esc(c.key)}" type="button">추가 등록</button>`;
        } else {
          btnHtml = `<button class="btn btn-primary btn-xs" data-card-dl="${esc(c.key)}" type="button">다운로드</button>`;
        }

        return `
          <article class="vod-card">
            <div class="vod-card-top">
              <span class="status-pill ${sClass}">${sLabel}</span>
              <div class="btn-row">
                <a href="${esc(c.source_url)}" target="_blank" rel="noopener" class="muted-text" style="text-decoration:none;">원본 ↗</a>
                <button class="btn-icon" data-remove-card="${esc(c.key)}" type="button">✕</button>
              </div>
            </div>
            <div class="vod-card-title">${esc(c.title)}</div>
            <div class="vod-card-meta">
              <span>@${esc(c.streamer_login)}</span>
              <span>${esc(formatLocalDate(c.started_at))}</span>
              <span>${esc(formatDuration(c.duration_seconds))}</span>
              ${c.estimated_size_gb ? `<span>~${c.estimated_size_gb} GB</span>` : ""}
            </div>
            <div class="vod-card-reason ${reasonClass}">${esc(c.reason)}</div>
            ${c.disk_warning ? `<div class="vod-card-reason warn">${esc(c.disk_warning)}</div>` : ""}
            <div class="vod-card-actions">${qualityOpts}${btnHtml}</div>
          </article>`;
      })
      .join("");

    grid.querySelectorAll("[data-remove-card]").forEach((btn) =>
      btn.addEventListener("click", () => api(`/api/vod/cards/${encodeURIComponent(btn.dataset.removeCard)}`, { method: "DELETE" }).catch(() => {}))
    );
    grid.querySelectorAll("[data-card-dl]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const key = btn.dataset.cardDl;
        const card = state.vodCards.find((x) => x.key === key);
        if (!card || !card.qualities || !card.qualities.length) return;
        const sel = grid.querySelector(`[data-card-quality="${CSS.escape(key)}"]`);
        const q = card.qualities.find((x) => x.id === (sel ? sel.value : card.qualities[0].id)) || card.qualities[0];
        try {
          await api("/api/vod/downloads", {
            method: "POST",
            body: JSON.stringify({
              card_key: card.key,
              streamer_login: card.streamer_login,
              streamer_display_name: card.streamer_display_name,
              title: card.title,
              started_at: card.started_at,
              duration_seconds: card.duration_seconds,
              quality_id: q.id,
              quality_label: q.label,
              m3u8_url: q.m3u8_url,
              unmuted_m3u8_url: q.unmuted_m3u8_url,
              is_muted_source: card.status === "muted",
            }),
          });
          showToast(`대기열 등록 완료 (${q.label})`);
        } catch (e) {
          showToast(e.message, "err");
        }
      });
    });
  }

  // --------------------------------------------------------------------------
  // TAB 3: Library & MP4 Converter
  // --------------------------------------------------------------------------
  async function fetchLibrary() {
    try {
      const data = await api("/api/library");
      state.library = data.library;
      state.converter = data.converter;
      state.disk = data.disk;
      renderLibrary();
      renderConverterProgress();
      renderDiskStatus();
      renderGlobalStatus();
    } catch (e) {
      showToast(e.message, "err");
    }
  }

  function scheduleLibraryRefresh() {
    if (libRefreshTimer) clearTimeout(libRefreshTimer);
    libRefreshTimer = setTimeout(() => {
      if (state.activeTab === "library") fetchLibrary();
    }, 350);
  }

  function renderConverterProgress() {
    const c = state.converter || {};
    const card = $("#convertProgressCard");
    if (!c.is_converting) {
      card.classList.add("hidden");
      return;
    }
    card.classList.remove("hidden");
    $("#convCurrentFile").textContent = c.current_file || "준비 중...";
    $("#convSpeed").textContent = c.speed ? `속도 ${c.speed}` : "";
    $("#convProgressBar").style.width = `${Math.min(100, Math.max(0, Number(c.progress || 0)))}%`;
    $("#convProgressText").textContent = c.progress_text || "변환 중...";
    $("#convQueueCounter").textContent = `${c.queue_done || 0} / ${c.queue_total || 0}`;
  }

  function renderLibrary() {
    const lib = state.library;
    if (!lib) return;

    $("#librarySummarySub").textContent =
      `총 ${lib.total_files}개 (${lib.total_size_label}) · MP4 ${lib.mp4_count} · 미변환 TS ${lib.unconverted_ts_count}`;

    const chipsEl = $("#libStreamerChips");
    chipsEl.innerHTML = [
      `<button class="chip ${state.libStreamerFilter === "all" ? "active" : ""}" data-lib-sid="all" type="button">전체 <span class="chip-count">${lib.total_files}</span></button>`,
      ...(lib.streamers || []).map(
        (s) => `<button class="chip ${state.libStreamerFilter === s.id ? "active" : ""}" data-lib-sid="${esc(s.id)}" type="button">${esc(s.name)} <span class="chip-count">${s.count}</span></button>`
      ),
    ].join("");
    chipsEl.querySelectorAll("[data-lib-sid]").forEach((btn) =>
      btn.addEventListener("click", () => {
        state.libStreamerFilter = btn.dataset.libSid;
        state.libSelectedPaths.clear();
        renderLibrary();
      })
    );

    const q = (state.libSearch || "").trim().toLowerCase();
    const filtered = (lib.files || []).filter((f) => {
      if (state.libStreamerFilter !== "all" && f.streamer_id !== state.libStreamerFilter) return false;
      if (state.libTypeFilter === "pending_ts" && !(f.ext === "ts" && !f.has_mp4)) return false;
      if (state.libTypeFilter === "mp4" && f.ext !== "mp4") return false;
      if (q && !f.filename.toLowerCase().includes(q) && !f.streamer_name.toLowerCase().includes(q)) return false;
      return true;
    });

    const tbody = $("#libTableBody");
    const emptyEl = $("#libEmptyState");
    if (!filtered.length) {
      tbody.innerHTML = "";
      emptyEl.classList.remove("hidden");
      updateSelectedConvertBtn();
      return;
    }
    emptyEl.classList.add("hidden");

    tbody.innerHTML = filtered
      .map((f) => {
        let badge = `<span class="status-pill blue">MP4</span>`;
        if (f.is_recording) badge = `<span class="status-pill red">● 녹화 중</span>`;
        else if (f.ext === "ts" && !f.has_mp4) badge = `<span class="status-pill amber">미변환 TS</span>`;
        else if (f.ext === "ts" && f.has_mp4) badge = `<span class="status-pill gray">원본 TS</span>`;
        else if (f.kind === "vod") badge = `<span class="status-pill green">VOD</span>`;

        const checked = state.libSelectedPaths.has(f.rel_path) ? "checked" : "";
        const convBtn = f.can_convert
          ? `<button class="btn btn-secondary btn-xs" data-conv-one="${esc(f.rel_path)}" type="button">${f.has_mp4 ? "재변환" : "변환"}</button>`
          : "";

        return `
          <tr>
            <td class="col-chk">${f.can_convert ? `<input type="checkbox" data-chk-file="${esc(f.rel_path)}" ${checked} />` : ""}</td>
            <td class="col-badge">${badge}</td>
            <td class="file-name-cell">${esc(f.filename)}<span class="file-streamer-tag">${esc(f.streamer_name)}</span></td>
            <td class="col-date mono">${esc(f.date_label)}</td>
            <td class="col-size mono">${esc(f.size_label)}</td>
            <td class="col-actions">
              <div class="btn-row" style="justify-content:flex-end;">
                ${convBtn}
                <button class="btn btn-ghost btn-xs" data-open-ext="${esc(f.rel_path)}" type="button">열기</button>
                <button class="btn btn-ghost btn-xs" data-open-dir="${esc(f.rel_path)}" type="button">폴더</button>
              </div>
            </td>
          </tr>`;
      })
      .join("");

    tbody.querySelectorAll("[data-chk-file]").forEach((chk) =>
      chk.addEventListener("change", () => {
        if (chk.checked) state.libSelectedPaths.add(chk.dataset.chkFile);
        else state.libSelectedPaths.delete(chk.dataset.chkFile);
        updateSelectedConvertBtn();
      })
    );
    tbody.querySelectorAll("[data-conv-one]").forEach((btn) =>
      btn.addEventListener("click", async () => {
        try {
          const res = await api("/api/convert", {
            method: "POST",
            body: JSON.stringify({ mode: "selected", rel_paths: [btn.dataset.convOne], force_overwrite: true }),
          });
          showToast(res.message);
        } catch (e) {
          showToast(e.message, "err");
        }
      })
    );
    tbody.querySelectorAll("[data-open-ext]").forEach((btn) =>
      btn.addEventListener("click", () =>
        api("/api/files/open-external", { method: "POST", body: JSON.stringify({ rel_path: btn.dataset.openExt }) }).catch((e) => showToast(e.message, "err"))
      )
    );
    tbody.querySelectorAll("[data-open-dir]").forEach((btn) =>
      btn.addEventListener("click", () =>
        api("/api/files/open-folder", { method: "POST", body: JSON.stringify({ rel_path: btn.dataset.openDir }) }).catch((e) => showToast(e.message, "err"))
      )
    );

    updateSelectedConvertBtn();
  }

  function updateSelectedConvertBtn() {
    const cnt = state.libSelectedPaths.size;
    const btn = $("#btnConvertSelected");
    btn.textContent = `선택 변환 (${cnt})`;
    btn.disabled = cnt === 0;
  }

  // --------------------------------------------------------------------------
  // TAB 4: Settings
  // --------------------------------------------------------------------------
  function renderSettingsForm() {
    const c = state.config || {};
    $("#setOutputDir").value = c.output_dir || "";
    $("#setUseSubfolder").checked = Boolean(c.use_streamer_subfolder ?? true);
    $("#setQuality").value = c.quality || "best";
    $("#setSegDuration").value = c.segment_duration || "01:00:00";
    $("#setUseProxy").checked = Boolean(c.use_adblock_proxy ?? true);
    $("#setProxyUrls").value = c.proxy_urls || "";
    $("#setAutoConvert").checked = Boolean(c.auto_convert_mp4 ?? true);
    $("#setDeleteOriginal").checked = Boolean(c.converter_delete_original ?? false);
    $("#setVodConcurrent").value = String(c.vod_max_concurrent || 1);
    $("#setVodAutoUnmute").checked = Boolean(c.vod_auto_unmute ?? true);
    $("#setThemeMode").value = c.theme_mode || "Dark";

    const t = state.tools || {};
    const d = state.disk || {};
    const rows = [
      ["Streamlink", t.streamlink ? "정상" : "미감지", t.streamlink || "-", Boolean(t.streamlink)],
      ["FFmpeg", t.ffmpeg ? "정상" : "미감지", t.ffmpeg || "-", Boolean(t.ffmpeg)],
      ["저장 드라이브", `${d.drive || ""} 여유 ${Number(d.free_gb || 0).toFixed(1)} GB`, d.path || "", Number(d.free_gb || 0) >= 20],
    ];
    $("#systemDiagList").innerHTML = rows
      .map(
        ([name, st, path, ok]) => `
        <div class="diag-item">
          <div><strong>${esc(name)}</strong> <span class="status-pill ${ok ? "green" : "amber"}" style="margin-left:5px">${esc(st)}</span></div>
          <span class="diag-path mono" title="${esc(path)}">${esc(path)}</span>
        </div>`
      )
      .join("");
  }

  async function saveSettings() {
    const payload = {
      output_dir: $("#setOutputDir").value.trim(),
      use_streamer_subfolder: $("#setUseSubfolder").checked,
      quality: $("#setQuality").value.trim() || "best",
      segment_duration: $("#setSegDuration").value.trim() || "01:00:00",
      use_adblock_proxy: $("#setUseProxy").checked,
      proxy_urls: $("#setProxyUrls").value.trim(),
      auto_convert_mp4: $("#setAutoConvert").checked,
      converter_delete_original: $("#setDeleteOriginal").checked,
      vod_max_concurrent: Number($("#setVodConcurrent").value) || 1,
      vod_auto_unmute: $("#setVodAutoUnmute").checked,
      theme_mode: $("#setThemeMode").value,
    };
    try {
      const res = await api("/api/settings", { method: "POST", body: JSON.stringify(payload) });
      state.config = res.config;
      state.disk = res.disk;
      applyTheme(state.config.theme_mode);
      renderSettingsForm();
      renderHeroRecorder();
      renderDiskStatus();
      renderVodQueue();
      showToast("설정이 저장되었습니다.");
    } catch (e) {
      showToast(e.message, "err");
    }
  }

  async function triggerSafeShutdown() {
    try {
      await api("/api/system/shutdown", { method: "POST", body: JSON.stringify({ force: false }) });
      showToast("통합 서버를 안전하게 종료합니다.", "warn");
    } catch (err) {
      if (err.status === 409) {
        if (confirm(`${err.message}\n\n진행 중인 작업을 안전하게 중단하고 통합 서버를 종료할까요?`)) {
          await api("/api/system/shutdown", { method: "POST", body: JSON.stringify({ force: true }) }).catch(() => {});
          showToast("통합 서버를 안전하게 종료합니다.", "warn");
        }
      } else {
        showToast(err.message, "err");
      }
    }
  }

  // --------------------------------------------------------------------------
  // Streamer Add / Edit Modal
  // --------------------------------------------------------------------------
  function renderColorSwatches() {
    $("#colorSwatches").innerHTML = PROFILE_COLORS.map(
      (col) => `<button type="button" class="color-swatch ${col === state.modalColor ? "selected" : ""}" style="background:${col}" data-swatch="${col}"></button>`
    ).join("");
    $$("[data-swatch]").forEach((btn) =>
      btn.addEventListener("click", () => {
        state.modalColor = btn.dataset.swatch;
        renderColorSwatches();
      })
    );
  }

  function openStreamerModal(editProfile = null) {
    const idInput = $("#modalStreamerId");
    const nameInput = $("#modalStreamerName");
    if (editProfile) {
      $("#streamerModalTitle").textContent = "스트리머 정보 수정";
      $("#modalEditMode").value = editProfile.id;
      idInput.value = editProfile.id;
      idInput.disabled = true;
      nameInput.value = editProfile.name;
      state.modalColor = editProfile.color || PROFILE_COLORS[0];
    } else {
      $("#streamerModalTitle").textContent = "스트리머 추가";
      $("#modalEditMode").value = "";
      idInput.value = "";
      idInput.disabled = false;
      nameInput.value = "";
      state.modalColor = PROFILE_COLORS[state.streamers.length % PROFILE_COLORS.length];
    }
    renderColorSwatches();
    $("#streamerModalBackdrop").classList.remove("hidden");
    setTimeout(() => (editProfile ? nameInput : idInput).focus(), 30);
  }

  function closeStreamerModal() {
    $("#streamerModalBackdrop").classList.add("hidden");
  }

  // --------------------------------------------------------------------------
  // SSE Sync
  // --------------------------------------------------------------------------
  function applySnapshot(snap) {
    state.config = snap.config || {};
    state.selectedStreamerId = snap.selected_streamer_id || "";
    state.streamers = snap.streamers || [];
    state.recordings = snap.recordings || [];
    lastRecIdsKey = state.recordings.map((r) => `${r.streamer_id}:${r.state}`).sort().join(",");
    state.logs = snap.logs || [];
    state.converter = snap.converter || { is_converting: false };
    state.vodCards = snap.vod_cards || [];
    state.vodJobs = snap.vod_jobs || [];
    state.mediaServer = snap.media_server || null;
    state.recorderServer = snap.recorder_server || { url: window.location.origin };
    state.disk = snap.disk || null;
    state.tools = snap.tools || {};

    applyTheme(state.config.theme_mode);
    renderToolWarnings();
    renderServerStatus();
    renderStreamers();
    renderLogs();
    renderVodCards();
    renderVodQueue();
    renderDiskStatus();
    renderConverterProgress();
    renderSettingsForm();
    renderGlobalStatus();
    if (state.activeTab === "library") fetchLibrary();
  }

  function connectSSE() {
    if (eventSource) {
      try { eventSource.close(); } catch {}
    }
    eventSource = new EventSource("/api/events");
    eventSource.onopen = () => { $("#connDot").className = "conn-dot online"; };
    eventSource.onerror = () => {
      $("#connDot").className = "conn-dot offline";
      try { eventSource.close(); } catch {}
      if (reconnectTimer) clearTimeout(reconnectTimer);
      reconnectTimer = setTimeout(connectSSE, 2000);
    };

    eventSource.addEventListener("snapshot", (e) => applySnapshot(JSON.parse(e.data)));
    eventSource.addEventListener("media_server_update", (e) => {
      state.mediaServer = JSON.parse(e.data);
      renderServerStatus();
    });
    eventSource.addEventListener("streamers_update", (e) => {
      const d = JSON.parse(e.data);
      state.selectedStreamerId = d.selected_streamer_id;
      state.streamers = d.streamers || [];
      renderStreamers();
    });
    eventSource.addEventListener("recording_update", (e) => {
      const d = JSON.parse(e.data);
      state.recordings = d.sessions || [];
      const nextKey = state.recordings.map((r) => `${r.streamer_id}:${r.state}`).sort().join(",");
      if (nextKey !== lastRecIdsKey) {
        lastRecIdsKey = nextKey;
        renderStreamers();
        renderHeroRecorder();
        renderGlobalStatus();
      } else {
        // Zero DOM rebuild / zero layout shift on 1-second metric ticks!
        updateHeroMetricsOnly();
      }
    });
    eventSource.addEventListener("recorder_log", (e) => appendLogLine(JSON.parse(e.data)));
    eventSource.addEventListener("recorder_logs_cleared", () => {
      state.logs = [];
      renderLogs();
    });
    eventSource.addEventListener("converter_update", (e) => {
      state.converter = JSON.parse(e.data);
      renderConverterProgress();
      renderGlobalStatus();
    });
    eventSource.addEventListener("library_changed", scheduleLibraryRefresh);
    eventSource.addEventListener("vod_card_update", (e) => {
      const card = JSON.parse(e.data);
      const idx = state.vodCards.findIndex((c) => c.key === card.key);
      if (idx >= 0) state.vodCards[idx] = card;
      else state.vodCards.unshift(card);
      renderVodCards();
      renderDiskStatus();
    });
    eventSource.addEventListener("vod_card_removed", (e) => {
      const d = JSON.parse(e.data);
      state.vodCards = state.vodCards.filter((c) => c.key !== d.key);
      renderVodCards();
    });
    eventSource.addEventListener("vod_cards_cleared", () => {
      state.vodCards = [];
      renderVodCards();
    });
    eventSource.addEventListener("vod_job_update", (e) => {
      const job = JSON.parse(e.data);
      const idx = state.vodJobs.findIndex((j) => j.id === job.id);
      if (idx >= 0) state.vodJobs[idx] = job;
      else state.vodJobs.unshift(job);
      renderVodQueue();
      renderVodCards();
      renderDiskStatus();
      renderGlobalStatus();
    });
    eventSource.addEventListener("vod_job_removed", (e) => {
      const d = JSON.parse(e.data);
      state.vodJobs = state.vodJobs.filter((j) => j.id !== d.id);
      renderVodQueue();
      renderGlobalStatus();
    });
    eventSource.addEventListener("settings_update", (e) => {
      const d = JSON.parse(e.data);
      state.config = d.config || state.config;
      state.disk = d.disk || state.disk;
      applyTheme(state.config.theme_mode);
      renderSettingsForm();
      renderHeroRecorder();
      renderDiskStatus();
      renderVodQueue();
    });
  }

  // --------------------------------------------------------------------------
  // Event Bindings
  // --------------------------------------------------------------------------
  function bindEvents() {
    $$(".nav-tab").forEach((btn) => btn.addEventListener("click", () => switchTab(btn.dataset.tab)));
    $("#btnThemeToggle").addEventListener("click", toggleQuickTheme);

    // Server popover
    $("#btnServerMenu").addEventListener("click", (e) => {
      e.stopPropagation();
      $("#serverPopover").classList.toggle("hidden");
    });
    document.addEventListener("click", (e) => {
      const pop = $("#serverPopover");
      if (!pop.classList.contains("hidden") && !e.target.closest(".server-menu-wrap")) {
        pop.classList.add("hidden");
      }
    });
    $$("[data-copy-target]").forEach((btn) =>
      btn.addEventListener("click", () => {
        const el = document.getElementById(btn.dataset.copyTarget);
        if (el) copyText(el.textContent.trim());
      })
    );
    $("#btnPopMediaToggle").addEventListener("click", toggleMediaServer);
    $("#btnSetMediaToggle").addEventListener("click", toggleMediaServer);
    $("#chkPopMediaAuto").addEventListener("change", (e) => setMediaAutostart(e.target.checked));
    $("#setMediaAutostart").addEventListener("change", (e) => setMediaAutostart(e.target.checked));
    $("#btnPopShutdown").addEventListener("click", triggerSafeShutdown);
    $("#btnSafeShutdown").addEventListener("click", triggerSafeShutdown);

    // Tab 1: Live
    $("#btnAddStreamer").addEventListener("click", () => openStreamerModal(null));
    $("#btnRefreshLive").addEventListener("click", async () => {
      await api("/api/streamers/refresh-live", { method: "POST" }).catch(() => {});
      showToast("방송 상태를 새로고침했습니다.");
    });
    $("#btnRecordToggle").addEventListener("click", () => {
      const sid = state.selectedStreamerId || (state.streamers[0] && state.streamers[0].id);
      if (!sid) return;
      if (getRecordingMap()[sid]) stopRecording(sid);
      else startRecording(sid);
    });
    $("#btnManualSplit").addEventListener("click", async () => {
      const sid = state.selectedStreamerId;
      if (!sid) return;
      try {
        const res = await api("/api/recording/split", { method: "POST", body: JSON.stringify({ streamer_id: sid }) });
        showToast(res.message);
      } catch (e) {
        showToast(e.message, "err");
      }
    });
    $("#btnOpenStreamerFolder").addEventListener("click", () =>
      api("/api/files/open-folder", {
        method: "POST",
        body: JSON.stringify({ streamer_id: state.selectedStreamerId || "all" }),
      }).catch((e) => showToast(e.message, "err"))
    );
    $("#btnJumpSettings").addEventListener("click", () => switchTab("settings"));
    $("#btnClearLogs").addEventListener("click", () => api("/api/logs/clear", { method: "POST" }).catch(() => {}));

    // Streamer modal
    $("#btnCloseStreamerModal").addEventListener("click", closeStreamerModal);
    $("#btnCancelStreamerModal").addEventListener("click", closeStreamerModal);
    $("#streamerModalBackdrop").addEventListener("click", (e) => {
      if (e.target === $("#streamerModalBackdrop")) closeStreamerModal();
    });
    $("#streamerModalForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const editId = $("#modalEditMode").value;
      const rawId = $("#modalStreamerId").value.trim();
      const name = $("#modalStreamerName").value.trim();
      try {
        if (editId) {
          await api(`/api/streamers/${encodeURIComponent(editId)}`, {
            method: "PUT",
            body: JSON.stringify({ name, color: state.modalColor }),
          });
          showToast("스트리머 정보를 수정했습니다.");
        } else {
          await api("/api/streamers", {
            method: "POST",
            body: JSON.stringify({ id: rawId, name, color: state.modalColor }),
          });
          showToast("스트리머를 추가했습니다.");
        }
        closeStreamerModal();
      } catch (err) {
        showToast(err.message, "err");
      }
    });

    // Tab 2: VOD
    $("#sgCustomForm").addEventListener("submit", (e) => {
      e.preventDefault();
      openSullyGnomeChannel($("#sgCustomInput").value);
    });
    $("#btnVodAnalyze").addEventListener("click", () => triggerVodAnalyze($("#vodLinksInput").value));
    $("#btnVodClearInput").addEventListener("click", () => { $("#vodLinksInput").value = ""; });
    $("#btnClearVodCards").addEventListener("click", () => api("/api/vod/cards/clear", { method: "POST" }).catch(() => {}));
    $("#btnOpenBaseRecDir").addEventListener("click", () =>
      api("/api/files/open-folder", { method: "POST", body: JSON.stringify({ streamer_id: "all" }) }).catch((e) => showToast(e.message, "err"))
    );
    $("#vodLinksInput").addEventListener("paste", (e) => {
      const pasted = (e.clipboardData || window.clipboardData).getData("text") || "";
      if (/sullygnome\.com\/channel\/[a-zA-Z0-9_]+.*\/stream\/\d+/i.test(pasted)) {
        setTimeout(() => {
          const val = $("#vodLinksInput").value.trim();
          if (val) triggerVodAnalyze(val);
        }, 40);
      }
    });

    // Tab 3: Library
    $$("#libTypeFilter .seg-btn").forEach((btn) =>
      btn.addEventListener("click", () => {
        $$("#libTypeFilter .seg-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state.libTypeFilter = btn.dataset.filter;
        renderLibrary();
      })
    );
    $("#libSearchInput").addEventListener("input", (e) => {
      state.libSearch = e.target.value;
      renderLibrary();
    });
    $("#chkSelectAllFiles").addEventListener("change", (e) => {
      state.libSelectedPaths.clear();
      if (e.target.checked) {
        $$("#libTableBody [data-chk-file]").forEach((chk) => {
          chk.checked = true;
          state.libSelectedPaths.add(chk.dataset.chkFile);
        });
      } else {
        $$("#libTableBody [data-chk-file]").forEach((chk) => { chk.checked = false; });
      }
      updateSelectedConvertBtn();
    });
    $("#btnConvertSelected").addEventListener("click", async () => {
      const paths = Array.from(state.libSelectedPaths);
      if (!paths.length) return;
      try {
        const res = await api("/api/convert", {
          method: "POST",
          body: JSON.stringify({ mode: "selected", rel_paths: paths, force_overwrite: false }),
        });
        state.libSelectedPaths.clear();
        $("#chkSelectAllFiles").checked = false;
        showToast(res.message);
      } catch (e) {
        showToast(e.message, "err");
      }
    });
    $("#btnConvertAll").addEventListener("click", async () => {
      try {
        const res = await api("/api/convert", {
          method: "POST",
          body: JSON.stringify({ mode: "all", streamer_id: state.libStreamerFilter }),
        });
        showToast(res.message, res.added > 0 ? "ok" : "warn");
      } catch (e) {
        showToast(e.message, "err");
      }
    });
    $("#btnCancelConvert").addEventListener("click", () => api("/api/convert/cancel", { method: "POST" }).catch(() => {}));
    $("#btnLibOpenFolder").addEventListener("click", () =>
      api("/api/files/open-folder", { method: "POST", body: JSON.stringify({ streamer_id: state.libStreamerFilter }) }).catch((e) => showToast(e.message, "err"))
    );
    $("#btnLibRefresh").addEventListener("click", fetchLibrary);

    // Tab 4: Settings
    $("#btnBrowseDir").addEventListener("click", async () => {
      try {
        const res = await api("/api/settings/browse-folder", { method: "POST" });
        if (res.selected && res.output_dir) {
          $("#setOutputDir").value = res.output_dir;
          showToast("저장 폴더를 변경했습니다.");
        }
      } catch (e) {
        showToast(e.message, "err");
      }
    });
    $("#btnSettingsOpenDir").addEventListener("click", () =>
      api("/api/files/open-folder", { method: "POST", body: JSON.stringify({ streamer_id: "all" }) }).catch((e) => showToast(e.message, "err"))
    );
    $("#btnSaveSettings").addEventListener("click", saveSettings);
  }

  bindEvents();
  connectSSE();
})();
