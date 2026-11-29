/* ==========================================================================
   TAB 2: VOD Recovery (SullyGnome Launcher, Queue & Analyzed Cards)
   ========================================================================== */

import {
  ACTIVE_JOB_STATUSES,
  state,
  $,
  esc,
  formatBytes,
  formatSpeed,
  formatDuration,
  formatLocalDate,
  showToast,
  api,
  renderDiskBanner,
  renderGlobalStatus,
} from "./core.js";
import { quickAddToWatchlist } from "./watchlist.js";

const VOD_BADGE_MAP = {
  queued: ["gray", "대기 중"],
  preparing: ["blue", "플레이리스트 분석"],
  downloading: ["blue", "다운로드 중"],
  muxing: ["green", "MP4 병합 중"],
  completed: ["green", "완료"],
  failed: ["red", "실패"],
  cancelled: ["gray", "취소됨"],
};

const VOD_STATUS_RANK = {
  downloading: 0,
  muxing: 0,
  preparing: 1,
  queued: 2,
  failed: 3,
  cancelled: 4,
  completed: 5,
};

let lastVodQueueStructKey = "";

export function renderSullyGnomeChips() {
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
}

export function openSullyGnomeChannel(rawId) {
  const clean = (rawId || "").trim().replace(/^@/, "").toLowerCase();
  if (!/^[a-z0-9_]{2,25}$/.test(clean)) {
    showToast("올바른 트위치 스트리머 ID를 입력해 주세요.", "warn");
    return;
  }
  window.open(`https://sullygnome.com/channel/${encodeURIComponent(clean)}/streams`, "_blank", "noopener");
}

export function renderDiskStatus() {
  const specificWarning =
    state.vodJobs.find((j) => ACTIVE_JOB_STATUSES.has(j.status) && j.disk_warning)?.disk_warning ||
    state.vodCards.find((c) => ["alive", "muted"].includes(c.status) && c.disk_warning)?.disk_warning ||
    "";

  renderDiskBanner({
    disk: state.disk,
    pill: $("#vodDiskPill"),
    banner: $("#vodDiskWarnBanner"),
    thresholdGb: 30,
    specificWarning,
    lowMessage: (drive, freeGb) =>
      `주의: ${drive} 드라이브 여유 공간 ${freeGb.toFixed(1)} GB (대용량 VOD는 50GB 이상 권장)`,
  });
}

export async function triggerVodAnalyze(rawText) {
  const text = (rawText || "").trim();
  if (!text) {
    showToast("SullyGnome 방송 링크를 붙여넣어 주세요.", "warn");
    return;
  }
  const autoEnqueue = Boolean(state.config?.vod_auto_enqueue ?? true);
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

function getSortedVodJobs() {
  return [...state.vodJobs].sort((a, b) => {
    const ra = VOD_STATUS_RANK[a.status] ?? 9;
    const rb = VOD_STATUS_RANK[b.status] ?? 9;
    if (ra !== rb) return ra - rb;
    if (ra <= 2) return (a.created_at || 0) - (b.created_at || 0);
    return (b.updated_at || b.created_at || 0) - (a.updated_at || a.created_at || 0);
  });
}

function formatVodBytesText(j) {
  if (j.status === "completed" && j.file_size_bytes) return formatBytes(j.file_size_bytes);
  return j.downloaded_bytes ? formatBytes(j.downloaded_bytes) : "";
}

function patchVodQueueInPlace(listEl, sortedJobs) {
  for (const j of sortedJobs) {
    const item = listEl.querySelector(`[data-job-id="${CSS.escape(j.id)}"]`);
    if (!item) return false;
    const pct = Math.min(100, Math.max(0, Number(j.progress || 0)));
    const spd = formatSpeed(j.speed_bps);
    const bytesTxt = formatVodBytesText(j);

    const fill = item.querySelector(".progress-bar-fill");
    if (fill) fill.style.width = `${pct}%`;

    const phaseEl = item.querySelector("[data-job-phase]");
    if (phaseEl) phaseEl.textContent = j.error ? `${j.phase_message}: ${j.error}` : (j.phase_message || "");

    const metricsEl = item.querySelector("[data-job-metrics]");
    if (metricsEl) {
      metricsEl.textContent = `${pct.toFixed(1)}%${spd ? ` · ${spd}` : ""}${bytesTxt ? ` · ${bytesTxt}` : ""}`;
    }

    const warnEl = item.querySelector("[data-job-disk-warn]");
    if (warnEl) {
      warnEl.textContent = j.disk_warning || "";
      warnEl.classList.toggle("hidden", !j.disk_warning);
    }
  }
  return true;
}

export function renderVodQueue() {
  const listEl = $("#vodQueueList");
  $("#vodQueueCount").textContent = String(state.vodJobs.length);
  const maxConc = (state.config && state.config.vod_max_concurrent) || 1;
  $("#vodQueueSub").textContent = `동시 ${maxConc}개 · 탭 닫아도 유지`;

  if (!state.vodJobs.length) {
    lastVodQueueStructKey = "";
    listEl.innerHTML = `<div class="empty-block"><p class="empty-title">진행 중인 VOD 다운로드 없음</p><p class="empty-sub">위 입력창에 SullyGnome 링크를 붙여넣으면 자동으로 시작됩니다.</p></div>`;
    return;
  }

  const sortedJobs = getSortedVodJobs();
  const structKey = sortedJobs.map((j) => `${j.id}:${j.status}`).join("|");
  if (
    structKey === lastVodQueueStructKey &&
    listEl.querySelectorAll("[data-job-id]").length === sortedJobs.length &&
    patchVodQueueInPlace(listEl, sortedJobs)
  ) {
    return;
  }
  lastVodQueueStructKey = structKey;

  listEl.innerHTML = sortedJobs
    .map((j) => {
      const [bClass, bLabel] = VOD_BADGE_MAP[j.status] || ["gray", j.status];
      const pct = Math.min(100, Math.max(0, Number(j.progress || 0)));
      const barColor = j.status === "completed" ? "green" : j.status === "failed" ? "red" : "";
      const spd = formatSpeed(j.speed_bps);
      const bytesTxt = formatVodBytesText(j);

      let actions = "";
      if (ACTIVE_JOB_STATUSES.has(j.status)) {
        actions += `<button class="btn btn-danger-outline btn-xs" data-vod-cancel="${esc(j.id)}" type="button">취소</button>`;
      }
      if (j.status === "failed" || j.status === "cancelled") {
        actions += `<button class="btn btn-secondary btn-xs" data-vod-retry="${esc(j.id)}" type="button">재시도</button>`;
        actions += `<button class="btn btn-ghost btn-xs" data-vod-del="${esc(j.id)}" type="button">제거</button>`;
      }
      if (j.status === "completed") {
        actions += `<button class="btn btn-ghost btn-xs" data-vod-add-wl="${esc(j.id)}" type="button" title="볼 영상 목록에 추가">+ 볼 영상</button>`;
        actions += `<button class="btn btn-primary btn-xs" data-vod-folder="${esc(j.id)}" type="button">폴더</button>`;
        actions += `<button class="btn btn-ghost btn-xs" data-vod-del="${esc(j.id)}" type="button">정리</button>`;
      }

      return `
        <div class="queue-item" data-job-id="${esc(j.id)}">
          <div class="queue-top">
            <div class="queue-head-text">
              <div class="queue-title" title="${esc(j.title)}">${esc(j.title)}</div>
              <div class="queue-meta">@${esc(j.streamer_login)} · ${esc(j.quality_label)}${j.started_at ? ` · ${esc(formatLocalDate(j.started_at))}` : ""}</div>
            </div>
            <div class="btn-row">
              <span class="status-pill ${bClass}">${bLabel}</span>
              ${actions}
            </div>
          </div>
          <div class="progress-bar-wrap"><div class="progress-bar-fill ${barColor}" style="width:${pct}%"></div></div>
          <div class="queue-bottom">
            <span data-job-phase>${esc(j.error ? `${j.phase_message}: ${j.error}` : j.phase_message)}</span>
            <span class="mono" data-job-metrics>${pct.toFixed(1)}%${spd ? ` · ${spd}` : ""}${bytesTxt ? ` · ${bytesTxt}` : ""}</span>
          </div>
          <div class="vod-card-reason warn${j.disk_warning ? "" : " hidden"}" data-job-disk-warn style="margin-top:6px">${esc(j.disk_warning || "")}</div>
        </div>`;
    })
    .join("");
}

export function renderVodCards() {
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
      const hasActiveLinkedJob = state.vodJobs.some(
        (j) => j.card_key === c.key && ACTIVE_JOB_STATUSES.has(j.status)
      );

      const qualityOpts = recoverable
        ? `<select class="select" data-card-quality="${esc(c.key)}">${c.qualities
            .map((q) => `<option value="${esc(q.id)}" ${q.id === c.default_quality ? "selected" : ""}>${esc(q.label)}</option>`)
            .join("")}</select>`
        : "";

      let btnHtml = "";
      if (c.status === "analyzing") btnHtml = `<button class="btn btn-ghost btn-xs" disabled type="button">분석 중</button>`;
      else if (!recoverable) btnHtml = `<button class="btn btn-ghost btn-xs" disabled type="button">다운로드 불가</button>`;
      else if (hasActiveLinkedJob) {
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
          <div class="vod-card-title" title="${esc(c.title)}">${esc(c.title)}</div>
          <div class="vod-card-meta">
            <span>@${esc(c.streamer_login)}</span>
            <span>${esc(formatLocalDate(c.started_at))}</span>
            <span>${esc(formatDuration(c.duration_seconds))}</span>
            ${c.estimated_size_gb ? `<span>~${c.estimated_size_gb} GB</span>` : ""}
          </div>
          <div class="vod-card-reason ${reasonClass}">${esc(c.reason)}</div>
          ${c.disk_warning ? `<div class="vod-card-reason warn">${esc(c.disk_warning)}</div>` : ""}
          <div class="vod-card-actions">
            ${qualityOpts}
            <button class="btn btn-ghost btn-xs" data-card-add-wl="${esc(c.key)}" type="button" title="볼 영상 목록에 추가">+ 볼 영상</button>
            ${btnHtml}
          </div>
        </article>`;
    })
    .join("");
}

export function handleVodJobUpdate(job) {
  const idx = state.vodJobs.findIndex((j) => j.id === job.id);
  const prevJob = idx >= 0 ? state.vodJobs[idx] : null;
  const wasActive = prevJob ? ACTIVE_JOB_STATUSES.has(prevJob.status) : false;
  const isActive = ACTIVE_JOB_STATUSES.has(job.status);

  if (idx >= 0) state.vodJobs[idx] = job;
  else state.vodJobs.push(job);

  renderVodQueue();
  if (wasActive !== isActive) {
    renderVodCards();
  }
  renderDiskStatus();
  renderGlobalStatus();
}

export function handleVodJobRemoved(id) {
  const prevJob = state.vodJobs.find((j) => j.id === id);
  const wasActive = prevJob ? ACTIVE_JOB_STATUSES.has(prevJob.status) : false;
  state.vodJobs = state.vodJobs.filter((j) => j.id !== id);
  renderVodQueue();
  if (wasActive) {
    renderVodCards();
  }
  renderGlobalStatus();
}

export function bindVodEvents() {
  // Event delegation on #sgStreamerChips
  $("#sgStreamerChips").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-open-sg]");
    if (btn) openSullyGnomeChannel(btn.dataset.openSg);
  });

  // Event delegation on #vodQueueList
  $("#vodQueueList").addEventListener("click", (e) => {
    const cancelBtn = e.target.closest("[data-vod-cancel]");
    if (cancelBtn) {
      api(`/api/vod/downloads/${cancelBtn.dataset.vodCancel}/cancel`, { method: "POST" }).catch((err) => showToast(err.message, "err"));
      return;
    }
    const retryBtn = e.target.closest("[data-vod-retry]");
    if (retryBtn) {
      api(`/api/vod/downloads/${retryBtn.dataset.vodRetry}/retry`, { method: "POST" }).catch((err) => showToast(err.message, "err"));
      return;
    }
    const delBtn = e.target.closest("[data-vod-del]");
    if (delBtn) {
      api(`/api/vod/downloads/${delBtn.dataset.vodDel}`, { method: "DELETE" }).catch((err) => showToast(err.message, "err"));
      return;
    }
    const folderBtn = e.target.closest("[data-vod-folder]");
    if (folderBtn) {
      api(`/api/vod/downloads/${folderBtn.dataset.vodFolder}/open-folder`, { method: "POST" }).catch((err) => showToast(err.message, "err"));
      return;
    }
    const wlBtn = e.target.closest("[data-vod-add-wl]");
    if (wlBtn) {
      const job = state.vodJobs.find((j) => j.id === wlBtn.dataset.vodAddWl);
      if (job) {
        quickAddToWatchlist({
          url: job.output_path || job.m3u8_url || job.title,
          title: job.title || "",
          channel: job.streamer_display_name || job.streamer_login || "",
          platform: "streamrecorderJS",
        });
      }
    }
  });

  // Event delegation on #vodCardsGrid
  const grid = $("#vodCardsGrid");
  grid.addEventListener("click", async (e) => {
    const wlCardBtn = e.target.closest("[data-card-add-wl]");
    if (wlCardBtn) {
      const card = state.vodCards.find((x) => x.key === wlCardBtn.dataset.cardAddWl);
      if (card) {
        quickAddToWatchlist({
          url: card.source_url,
          title: card.title || "",
          channel: card.streamer_display_name || card.streamer_login || "",
          platform: "streamrecorderJS",
        });
      }
      return;
    }
    const remBtn = e.target.closest("[data-remove-card]");
    if (remBtn) {
      try {
        await api(`/api/vod/cards/${encodeURIComponent(remBtn.dataset.removeCard)}`, { method: "DELETE" });
      } catch (err) {
        showToast(err.message || "카드 삭제에 실패했습니다.", "err");
      }
      return;
    }

    const dlBtn = e.target.closest("[data-card-dl]");
    if (!dlBtn) return;
    const key = dlBtn.dataset.cardDl;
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
    } catch (err) {
      showToast(err.message, "err");
    }
  });

  $("#sgCustomForm").addEventListener("submit", (e) => {
    e.preventDefault();
    openSullyGnomeChannel($("#sgCustomInput").value);
  });
  $("#btnVodAnalyze").addEventListener("click", () => triggerVodAnalyze($("#vodLinksInput").value));
  $("#btnVodClearInput").addEventListener("click", () => { $("#vodLinksInput").value = ""; });
  $("#btnClearVodCards").addEventListener("click", async () => {
    try {
      await api("/api/vod/cards/clear", { method: "POST" });
    } catch (e) {
      showToast(e.message || "목록 비우기에 실패했습니다.", "err");
    }
  });
  $("#btnOpenBaseRecDir").addEventListener("click", () =>
    api("/api/files/open-folder", { method: "POST", body: JSON.stringify({ streamer_id: "all" }) }).catch((e) => showToast(e.message, "err"))
  );

  // Preserve auto-analyzing on paste even when #chkVodAutoEnqueue is unchecked
  const vodLinksInput = $("#vodLinksInput");
  let vodPasteAutoAnalyze = false;
  vodLinksInput.addEventListener("paste", (e) => {
    const pasted = e.clipboardData?.getData("text") || "";
    vodPasteAutoAnalyze = /sullygnome\.com\/channel\/[a-zA-Z0-9_]+.*\/stream\/\d+/i.test(pasted);
  });
  vodLinksInput.addEventListener("input", () => {
    if (!vodPasteAutoAnalyze) return;
    vodPasteAutoAnalyze = false;
    const val = vodLinksInput.value.trim();
    if (val) triggerVodAnalyze(val);
  });
}
