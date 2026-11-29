/* ==========================================================================
   Core Shared State, DOM Helpers, Formatting, Theme & Server Popover
   ========================================================================== */

export const PROFILE_COLORS = [
  "#3182F6", "#00C471", "#7B61FF", "#F04452",
  "#FF8A00", "#00A8C6", "#E04F9E", "#5C6BC0",
];

export const ACTIVE_JOB_STATUSES = new Set(["queued", "preparing", "downloading", "muxing"]);

export const state = {
  activeTab: "live",
  config: {},
  selectedStreamerId: "",
  streamers: [],
  recordings: [],
  logs: [],
  converter: { is_converting: false },
  vodCards: [],
  vodJobs: [],
  patreonAuth: null,
  patreonJobs: [],
  patreonCreators: [],
  patreonDisk: null,
  watchlist: { items: [], folders: [], streamers: [], settings: { view: "list", sort: "manual" } },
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
  intentionalShutdown: false,
};

export const $ = (sel) => document.querySelector(sel);
export const $$ = (sel) => Array.from(document.querySelectorAll(sel));

export function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

export function formatBytes(bytes) {
  const b = Number(bytes) || 0;
  if (b < 1024) return `${b} B`;
  if (b < 1024 ** 2) return `${(b / 1024).toFixed(1)} KB`;
  if (b < 1024 ** 3) return `${(b / (1024 ** 2)).toFixed(1)} MB`;
  return `${(b / (1024 ** 3)).toFixed(2)} GB`;
}

export function formatSpeed(bps) {
  const v = Number(bps) || 0;
  if (v <= 0) return "";
  if (v < 1024 * 1024) return `${(v / 1024).toFixed(0)} KB/s`;
  return `${(v / (1024 * 1024)).toFixed(1)} MB/s`;
}

export function formatDuration(sec) {
  const s = Math.max(0, Math.round(Number(sec) || 0));
  if (!s) return "-";
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  if (h > 0) return `${h}시간 ${m}분`;
  return `${Math.max(1, m)}분`;
}

export function formatLocalDate(isoStr) {
  if (!isoStr) return "날짜 미상";
  try {
    const d = new Date(isoStr);
    if (isNaN(d.getTime())) return isoStr;
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  } catch {
    return isoStr;
  }
}

export function showToast(msg, type = "ok") {
  const stack = $("#toastStack");
  if (!stack) return;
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

export async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    showToast(`복사됨: ${text}`);
  } catch {
    showToast("복사에 실패했습니다.", "err");
  }
}

export async function api(path, opts = {}) {
  const { headers, ...restOpts } = opts;
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(headers || {}) },
    ...restOpts,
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

/**
 * Shared disk pill & warning banner renderer used by both VOD and Patreon tabs.
 */
export function renderDiskBanner({ disk, pill, banner, thresholdGb, lowMessage, specificWarning = "" }) {
  if (!disk || !pill || !banner) return;
  const freeGb = Number(disk.free_gb || 0);
  const drive = disk.drive || "";
  pill.textContent = `${drive} 여유 ${freeGb.toFixed(1)} GB`;
  const isLow = freeGb > 0 && freeGb < thresholdGb;
  pill.classList.toggle("warn", isLow);

  if (specificWarning) {
    banner.textContent = specificWarning;
    banner.classList.remove("hidden");
  } else if (isLow) {
    banner.textContent = typeof lowMessage === "function" ? lowMessage(drive, freeGb) : lowMessage;
    banner.classList.remove("hidden");
  } else {
    banner.classList.add("hidden");
  }
}

// --------------------------------------------------------------------------
// Theme Management
// --------------------------------------------------------------------------
const systemThemeMedia = window.matchMedia("(prefers-color-scheme: light)");

export function applyTheme(mode) {
  const m = mode || "Dark";
  let resolved = "dark";
  if (m === "Light") resolved = "light";
  else if (m === "System") resolved = systemThemeMedia.matches ? "light" : "dark";
  document.documentElement.setAttribute("data-theme", resolved);
  try {
    localStorage.setItem("srjs_theme_mode", m);
    localStorage.setItem("srjs_theme", resolved);
  } catch {}
  const label = $("#themeToggleLabel");
  if (label) label.textContent = resolved === "dark" ? "다크" : "라이트";
}

export function initThemeListener() {
  try {
    const savedMode = localStorage.getItem("srjs_theme_mode");
    if (savedMode) applyTheme(savedMode);
  } catch {}
  systemThemeMedia.addEventListener("change", () => {
    if ((state.config?.theme_mode || "Dark") === "System") {
      applyTheme("System");
    }
  });
}

export async function toggleQuickTheme() {
  const cur = document.documentElement.getAttribute("data-theme") || "dark";
  const nextMode = cur === "dark" ? "Light" : "Dark";
  state.config.theme_mode = nextMode;
  applyTheme(nextMode);
  try {
    await api("/api/settings", { method: "POST", body: JSON.stringify({ theme_mode: nextMode }) });
  } catch (e) {
    showToast(e.message, "err");
  }
}

// --------------------------------------------------------------------------
// Global Badges, Tool Warnings & Server Popover
// --------------------------------------------------------------------------
export function renderGlobalStatus() {
  const recCount = state.recordings.length;
  const activeVodJobs = state.vodJobs.filter((j) => ACTIVE_JOB_STATUSES.has(j.status));
  const activePatreonJobs = state.patreonJobs.filter((j) => ACTIVE_JOB_STATUSES.has(j.status));
  const convActive = Boolean(state.converter && state.converter.is_converting);

  $("#badgeTabLive").textContent = String(recCount);
  $("#badgeTabLive").classList.toggle("hidden", recCount === 0);

  $("#badgeTabVod").textContent = String(activeVodJobs.length);
  $("#badgeTabVod").classList.toggle("hidden", activeVodJobs.length === 0);

  const bPat = $("#badgeTabPatreon");
  if (bPat) {
    bPat.textContent = String(activePatreonJobs.length);
    bPat.classList.toggle("hidden", activePatreonJobs.length === 0);
  }

  const bLib = $("#badgeTabLib");
  if (convActive) {
    bLib.textContent = `${Math.round(state.converter.progress || 0)}%`;
    bLib.classList.remove("hidden");
  } else {
    bLib.classList.add("hidden");
  }
}

export function renderToolWarnings() {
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

export function renderServerStatus() {
  const ms = state.mediaServer || { running: false, port: 8766, pc_url: "http://127.0.0.1:8766", lan_urls: [], autostart: false };
  const recUrl = (state.recorderServer && state.recorderServer.url) || window.location.origin;

  const pill = $("#btnServerMenu");
  pill.classList.toggle("media-on", Boolean(ms.running));
  $("#serverPillText").textContent = ms.running ? `서버 :${ms.port}` : "서버";

  $("#popRecUrl").textContent = recUrl;
  const popRecStatus = $("#popRecStatus");
  if (popRecStatus) {
    let recPort = "";
    try {
      recPort = new URL(recUrl).port;
    } catch {
      recPort = window.location.port || "";
    }
    popRecStatus.textContent = recPort ? `실행 중 (:${recPort})` : "실행 중";
  }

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
}

export async function toggleMediaServer() {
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

export async function setMediaAutostart(enabled) {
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

export function bindCoreEvents({ onSwitchTab, onSafeShutdown, onSafeRestart }) {
  $$(".nav-tab").forEach((btn) => btn.addEventListener("click", () => onSwitchTab(btn.dataset.tab)));
  $("#btnThemeToggle").addEventListener("click", toggleQuickTheme);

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

  const handleCopyDelegation = (e) => {
    const btn = e.target.closest("[data-copy-url]");
    if (btn) copyText(btn.dataset.copyUrl);
  };
  $("#popMediaUrls").addEventListener("click", handleCopyDelegation);
  $("#setServerAddressList").addEventListener("click", handleCopyDelegation);

  $("#btnPopMediaToggle").addEventListener("click", toggleMediaServer);
  $("#btnSetMediaToggle").addEventListener("click", toggleMediaServer);
  $("#chkPopMediaAuto").addEventListener("change", (e) => setMediaAutostart(e.target.checked));
  $("#setMediaAutostart").addEventListener("change", (e) => setMediaAutostart(e.target.checked));
  $("#btnPopShutdown").addEventListener("click", onSafeShutdown);
  $("#btnSafeShutdown").addEventListener("click", onSafeShutdown);
  $("#btnTopbarRefresh")?.addEventListener("click", () => window.location.reload());
  if (onSafeRestart) {
    $("#btnPopRestart")?.addEventListener("click", onSafeRestart);
    $("#btnSafeRestart")?.addEventListener("click", onSafeRestart);
  }
}
