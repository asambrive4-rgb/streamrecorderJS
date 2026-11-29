/* ==========================================================================
   TAB 2.5: Patreon Downloader (Auth, Queue & Recent Creators)
   ========================================================================== */

import {
  ACTIVE_JOB_STATUSES,
  state,
  $,
  esc,
  formatLocalDate,
  showToast,
  api,
  renderDiskBanner,
} from "./core.js";
import { quickAddToWatchlist } from "./watchlist.js";

const PATREON_STATUS_MAP = {
  queued: ["gray", "대기 중"],
  preparing: ["blue", "분석 중"],
  downloading: ["blue", "다운로드 중"],
  muxing: ["amber", "MP4 병합"],
  completed: ["green", "완료"],
  failed: ["red", "실패"],
  cancelled: ["gray", "취소됨"],
};

let lastPatreonQueueStructKey = "";

export function renderPatreonAuth() {
  const a = state.patreonAuth || {
    status: "unauthenticated",
    authenticated: false,
    user_name: "",
    message: "Patreon 계정에 로그인하면 구독 중인 크리에이터의 영상을 바로 내려받을 수 있습니다.",
  };

  const badgeMap = {
    authenticated: ["green", "인증됨"],
    logging_in: ["blue", "로그인 대기 중"],
    expired: ["red", "세션 만료"],
    unauthenticated: ["gray", "인증 필요"],
  };
  const [cls, label] = badgeMap[a.status] || ["gray", "인증 필요"];

  const badge = $("#patreonAuthBadge");
  if (badge) {
    badge.className = `status-pill ${cls}`;
    badge.textContent = label;
  }

  const meta = $("#patreonAuthMeta");
  if (meta) {
    if (a.status === "authenticated") {
      const who = a.user_name ? `<strong>${esc(a.user_name)}</strong> 계정 연동됨` : "Patreon 인증 완료";
      meta.innerHTML = `${who}${a.verified_at ? `<div class="muted-text" style="margin-top:2px;">확인: ${esc(a.verified_at)}</div>` : ""}`;
    } else {
      meta.textContent = a.message || "Patreon 로그인을 진행해 주세요.";
    }
  }

  const btnLogin = $("#btnPatreonLogin");
  if (btnLogin) {
    if (a.status === "logging_in") {
      btnLogin.textContent = "로그인 창 닫기";
      btnLogin.className = "btn btn-danger-outline btn-sm";
    } else if (a.status === "expired") {
      btnLogin.textContent = "인증 갱신 (다시 로그인)";
      btnLogin.className = "btn btn-primary btn-sm";
    } else if (a.status === "authenticated") {
      btnLogin.textContent = "계정 다시 로그인";
      btnLogin.className = "btn btn-secondary btn-sm";
    } else {
      btnLogin.textContent = "Patreon 로그인";
      btnLogin.className = "btn btn-primary btn-sm";
    }
  }

  const setBadge = $("#setPatreonAuthBadge");
  if (setBadge) {
    setBadge.className = `status-pill ${cls}`;
    setBadge.textContent = label;
  }
  const setDesc = $("#setPatreonAuthDesc");
  if (setDesc) {
    setDesc.textContent =
      a.status === "authenticated"
        ? `${a.user_name || "Patreon"} 계정 연동 중`
        : a.message || "원클릭 버튼으로 브라우저 로그인 후 자동 연동";
  }
  const setBtnLogin = $("#btnSetPatreonLogin");
  if (setBtnLogin) {
    setBtnLogin.textContent =
      a.status === "logging_in" ? "로그인 취소" : a.status === "expired" ? "인증 갱신" : "Patreon 로그인";
  }
}

export function renderPatreonDisk() {
  renderDiskBanner({
    disk: state.patreonDisk || state.disk,
    pill: $("#patreonDiskPill"),
    banner: $("#patreonDiskWarnBanner"),
    thresholdGb: 10,
    lowMessage: (drive, freeGb) =>
      `저장 드라이브(${drive}) 여유 공간이 ${freeGb.toFixed(1)} GB로 부족합니다. 다운로드 전 용량을 확보해 주세요.`,
  });
}

function buildPatreonJobMeta(j) {
  const kindTag = j.kind === "creator" ? "크리에이터" : j.kind === "post" ? "게시물" : "오류";
  const itemProgress = j.total_items > 1 ? ` · 항목 ${j.current_item_index}/${j.total_items}` : "";
  return `${kindTag}${j.creator_name ? ` · ${j.creator_name}` : ""}${itemProgress} · ${j.phase_message || ""}`;
}

function buildPatreonStats(j) {
  const statsBits = [];
  if (j.downloaded_count > 0) statsBits.push(`완료 ${j.downloaded_count}`);
  if (j.skipped_count > 0) statsBits.push(`건너뜀 ${j.skipped_count}`);
  if (j.speed_text) statsBits.push(j.speed_text);
  if (j.size_text) statsBits.push(j.size_text);
  return statsBits.join(" · ");
}

function patchPatreonQueueInPlace(el, sorted) {
  for (const j of sorted) {
    const item = el.querySelector(`[data-job-id="${CSS.escape(j.id)}"]`);
    if (!item) return false;

    const titleEl = item.querySelector("[data-pat-title-text]");
    if (titleEl) titleEl.textContent = j.title || j.url;

    const metaEl = item.querySelector("[data-pat-meta]");
    if (metaEl) metaEl.textContent = buildPatreonJobMeta(j);

    const subEl = item.querySelector("[data-pat-subline]");
    if (subEl) {
      const hasSub = Boolean(j.current_item_title && j.current_item_title !== j.title);
      subEl.classList.toggle("hidden", !hasSub);
      subEl.textContent = hasSub ? `현재: ${j.current_item_title}` : "";
      subEl.title = j.current_item_title || "";
    }

    const pct = Math.max(0, Math.min(100, Number(j.progress) || 0));
    const fill = item.querySelector(".progress-bar-fill");
    if (fill) fill.style.width = `${pct}%`;

    const pctEl = item.querySelector("[data-pat-pct]");
    if (pctEl) pctEl.textContent = `${pct.toFixed(1)}%`;

    const statsEl = item.querySelector("[data-pat-stats]");
    if (statsEl) statsEl.textContent = buildPatreonStats(j);

    const errEl = item.querySelector("[data-pat-errline]");
    if (errEl) {
      errEl.classList.toggle("hidden", !j.error);
      errEl.textContent = j.error || "";
    }
  }
  return true;
}

export function renderPatreonQueue() {
  const el = $("#patreonQueueList");
  if (!el) return;
  const jobs = state.patreonJobs || [];
  const activeCnt = jobs.filter((j) => ACTIVE_JOB_STATUSES.has(j.status)).length;
  $("#patreonQueueCount").textContent = String(jobs.length);
  $("#patreonQueueSub").textContent = activeCnt > 0 ? `진행 중 ${activeCnt}건` : "";

  if (!jobs.length) {
    lastPatreonQueueStructKey = "";
    el.innerHTML = `<div class="empty-block"><p class="empty-title">대기 중인 Patreon 다운로드가 없습니다</p><p class="empty-sub">좌측에 Patreon 게시물 또는 크리에이터 URL을 붙여넣고 시작해 주세요.</p></div>`;
    return;
  }

  const sorted = [...jobs].reverse();
  const structKey = sorted.map((j) => `${j.id}:${j.status}`).join("|");
  if (
    structKey === lastPatreonQueueStructKey &&
    el.querySelectorAll("[data-job-id]").length === sorted.length &&
    patchPatreonQueueInPlace(el, sorted)
  ) {
    return;
  }
  lastPatreonQueueStructKey = structKey;

  el.innerHTML = sorted
    .map((j) => {
      const [cls, label] = PATREON_STATUS_MAP[j.status] || ["gray", j.status];
      const isActive = ACTIVE_JOB_STATUSES.has(j.status);
      const pct = Math.max(0, Math.min(100, Number(j.progress) || 0));

      const actions = [];
      if (j.url && j.kind !== "invalid") {
        actions.push(`<button class="btn btn-ghost btn-xs" data-pat-add-wl="${esc(j.id)}" type="button" title="볼 영상 목록에 추가">+ 볼 영상</button>`);
      }
      if (isActive) {
        actions.push(`<button class="btn btn-danger btn-xs" data-pat-cancel="${esc(j.id)}" type="button">취소</button>`);
      } else {
        if (j.status === "failed" && j.error_code === "auth_required") {
          actions.push(`<button class="btn btn-primary btn-xs" data-pat-reauth="1" type="button">인증 갱신</button>`);
        }
        if ((j.status === "failed" || j.status === "cancelled") && j.kind !== "invalid") {
          actions.push(`<button class="btn btn-secondary btn-xs" data-pat-retry="${esc(j.id)}" type="button">재시도</button>`);
        }
        if (j.status === "completed") {
          actions.push(`<button class="btn btn-ghost btn-xs" data-pat-open="${esc(j.id)}" type="button">폴더</button>`);
        }
        actions.push(`<button class="btn btn-ghost btn-xs" data-pat-remove="${esc(j.id)}" type="button">삭제</button>`);
      }

      const hasSub = Boolean(j.current_item_title && j.current_item_title !== j.title);

      return `
        <div class="queue-item" data-job-id="${esc(j.id)}">
          <div class="queue-top">
            <div class="queue-head-text">
              <div class="queue-title" title="${esc(j.url)}">
                <span class="status-pill ${cls}" style="margin-right:5px;">${label}</span>
                <span data-pat-title-text>${esc(j.title || j.url)}</span>
              </div>
              <div class="queue-meta" data-pat-meta>${esc(buildPatreonJobMeta(j))}</div>
              <div class="queue-meta${hasSub ? "" : " hidden"}" data-pat-subline title="${esc(j.current_item_title || "")}">${hasSub ? `현재: ${esc(j.current_item_title)}` : ""}</div>
            </div>
            <div class="btn-row">${actions.join("")}</div>
          </div>
          ${isActive || j.status === "completed" ? `
            <div class="progress-bar-wrap">
              <div class="progress-bar-fill ${j.status === "completed" ? "green" : ""}" style="width:${pct}%"></div>
            </div>
            <div class="queue-meta mono" style="display:flex;justify-content:space-between;margin-top:4px;">
              <span data-pat-pct>${pct.toFixed(1)}%</span>
              <span data-pat-stats>${esc(buildPatreonStats(j))}</span>
            </div>
          ` : ""}
          <div class="queue-meta${j.error ? "" : " hidden"}" data-pat-errline style="color:var(--red);margin-top:4px;">${esc(j.error || "")}</div>
        </div>`;
    })
    .join("");
}

export function renderPatreonCreators() {
  const el = $("#patreonCreatorsList");
  if (!el) return;
  const creators = state.patreonCreators || [];
  $("#patreonCreatorCount").textContent = String(creators.length);

  if (!creators.length) {
    el.innerHTML = `<div class="empty-block"><p class="empty-title">최근 다운로드한 크리에이터가 없습니다</p><p class="empty-sub">다운로드가 완료되면 크리에이터별 폴더 바로가기가 여기에 표시됩니다.</p></div>`;
    return;
  }

  el.innerHTML = creators
    .map((c) => {
      const dt = c.last_downloaded_at ? formatLocalDate(new Date(c.last_downloaded_at * 1000).toISOString()) : "";
      return `
        <div class="patreon-creator-row">
          <div class="patreon-creator-info">
            <div class="patreon-creator-name">
              <span>${esc(c.name)}</span>
              <span class="count-tag">${Number(c.video_count || 0)}개</span>
            </div>
            <div class="patreon-creator-sub" title="${esc(c.last_title || "")}">
              ${dt ? `${esc(dt)} · ` : ""}${esc(c.last_title || c.folder || "")}
            </div>
          </div>
          <button class="btn btn-ghost btn-xs" data-pat-creator-folder="${esc(c.folder || "")}" type="button">폴더 열기</button>
        </div>`;
    })
    .join("");
}

export async function triggerPatreonLogin() {
  const isLoggingIn = state.patreonAuth && state.patreonAuth.status === "logging_in";
  try {
    const res = await api(isLoggingIn ? "/api/patreon/auth/cancel-login" : "/api/patreon/auth/login", { method: "POST" });
    state.patreonAuth = res.auth;
    renderPatreonAuth();
    showToast(isLoggingIn ? "Patreon 로그인을 취소했습니다." : "로그인 창이 열렸습니다. Patreon에 로그인해 주세요.");
  } catch (e) {
    showToast(e.message, "err");
  }
}

export async function triggerPatreonVerify() {
  try {
    const res = await api("/api/patreon/auth/verify", { method: "POST" });
    state.patreonAuth = res.auth;
    renderPatreonAuth();
    showToast(res.auth && res.auth.authenticated ? `인증 확인됨 (${res.auth.user_name || "Patreon"})` : (res.auth && res.auth.message) || "인증이 필요합니다.", res.auth && res.auth.authenticated ? "ok" : "warn");
  } catch (e) {
    showToast(e.message, "err");
  }
}

export async function triggerPatreonLogout() {
  try {
    const res = await api("/api/patreon/auth/logout", { method: "POST" });
    state.patreonAuth = res.auth;
    renderPatreonAuth();
    showToast("Patreon 로그아웃되었습니다.");
  } catch (e) {
    showToast(e.message, "err");
  }
}

export async function savePatreonManualCookie() {
  const raw = ($("#setPatreonCookieInput").value || "").trim();
  if (!raw) {
    showToast("session_id 값 또는 cookies.txt 내용을 입력해 주세요.", "warn");
    return;
  }
  try {
    const res = await api("/api/patreon/auth/cookie", {
      method: "POST",
      body: JSON.stringify({ cookie: raw }),
    });
    state.patreonAuth = res.auth;
    $("#setPatreonCookieInput").value = "";
    renderPatreonAuth();
    showToast(`Patreon 인증 완료 (${(res.auth && res.auth.user_name) || "계정 연동됨"})`);
  } catch (e) {
    showToast(e.message, "err");
  }
}

export async function triggerPatreonEnqueue() {
  const text = ($("#patreonLinksInput").value || "").trim();
  if (!text) {
    showToast("Patreon 게시물 또는 크리에이터 URL을 입력해 주세요.", "warn");
    return;
  }
  try {
    const res = await api("/api/patreon/downloads", {
      method: "POST",
      body: JSON.stringify({
        text,
        skip_duplicates: Boolean(state.config?.patreon_skip_duplicates ?? true),
        include_embeds: Boolean(state.config?.patreon_include_embeds ?? true),
      }),
    });
    $("#patreonLinksInput").value = "";
    if (res.added > 0 && res.invalid > 0) {
      showToast(`${res.added}건 대기열 추가됨 (잘못된 링크 ${res.invalid}건은 실패 표시)`, "warn");
    } else if (res.added > 0) {
      showToast(`${res.added}건 Patreon 다운로드 대기열에 추가했습니다.`);
    } else {
      showToast(`유효한 Patreon 링크가 없어 ${res.invalid}건 실패 처리되었습니다.`, "err");
    }
    if (res.disk_warning) {
      showToast(res.disk_warning, "warn");
    }
  } catch (e) {
    showToast(e.message, "err");
  }
}

export function bindPatreonEvents() {
  // Event delegation on #patreonQueueList
  $("#patreonQueueList").addEventListener("click", (e) => {
    const cancelBtn = e.target.closest("[data-pat-cancel]");
    if (cancelBtn) {
      api(`/api/patreon/downloads/${cancelBtn.dataset.patCancel}/cancel`, { method: "POST" }).catch((err) => showToast(err.message, "err"));
      return;
    }
    const retryBtn = e.target.closest("[data-pat-retry]");
    if (retryBtn) {
      api(`/api/patreon/downloads/${retryBtn.dataset.patRetry}/retry`, { method: "POST" })
        .then(() => showToast("재시도 대기열에 등록했습니다."))
        .catch((err) => showToast(err.message, "err"));
      return;
    }
    const openBtn = e.target.closest("[data-pat-open]");
    if (openBtn) {
      api(`/api/patreon/downloads/${openBtn.dataset.patOpen}/open-folder`, { method: "POST" }).catch((err) => showToast(err.message, "err"));
      return;
    }
    const removeBtn = e.target.closest("[data-pat-remove]");
    if (removeBtn) {
      api(`/api/patreon/downloads/${removeBtn.dataset.patRemove}`, { method: "DELETE" }).catch((err) => showToast(err.message, "err"));
      return;
    }
    const reauthBtn = e.target.closest("[data-pat-reauth]");
    if (reauthBtn) {
      triggerPatreonLogin();
      return;
    }
    const wlBtn = e.target.closest("[data-pat-add-wl]");
    if (wlBtn) {
      const job = (state.patreonJobs || []).find((j) => j.id === wlBtn.dataset.patAddWl);
      if (job && job.url) {
        quickAddToWatchlist({
          url: job.url,
          title: job.title && job.title !== job.url ? job.title : "",
          channel: job.creator_name || "",
          platform: "patreon",
          memo: job.output_path ? `로컬 파일: ${job.output_path}` : "",
        });
      }
    }
  });

  // Event delegation on #patreonCreatorsList
  $("#patreonCreatorsList").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-pat-creator-folder]");
    if (!btn) return;
    api("/api/patreon/creators/open-folder", {
      method: "POST",
      body: JSON.stringify({ folder: btn.dataset.patCreatorFolder }),
    }).catch((err) => showToast(err.message, "err"));
  });

  $("#btnPatreonLogin").addEventListener("click", triggerPatreonLogin);
  $("#btnPatreonVerify").addEventListener("click", triggerPatreonVerify);
  $("#btnPatreonClearInput").addEventListener("click", () => { $("#patreonLinksInput").value = ""; });
  $("#btnPatreonEnqueue").addEventListener("click", triggerPatreonEnqueue);

  const patreonLinksInput = $("#patreonLinksInput");
  let patreonPasteAutoEnqueue = false;
  patreonLinksInput.addEventListener("paste", (e) => {
    if (!(state.config?.patreon_auto_enqueue ?? true)) {
      patreonPasteAutoEnqueue = false;
      return;
    }
    const pasted = e.clipboardData?.getData("text") || "";
    patreonPasteAutoEnqueue = /(?:https?:\/\/)?(?:www\.|m\.)?patreon\.com\/[^\s]+/i.test(pasted);
  });
  patreonLinksInput.addEventListener("input", () => {
    if (!patreonPasteAutoEnqueue) return;
    patreonPasteAutoEnqueue = false;
    const val = patreonLinksInput.value.trim();
    if (val) triggerPatreonEnqueue();
  });

  $("#btnPatreonClearFinished").addEventListener("click", async () => {
    try {
      const res = await api("/api/patreon/downloads/clear-finished", { method: "POST" });
      showToast(res.removed > 0 ? `완료/실패 항목 ${res.removed}건을 정리했습니다.` : "정리할 항목이 없습니다.");
    } catch (e) {
      showToast(e.message, "err");
    }
  });
  $("#btnPatreonOpenDir").addEventListener("click", () =>
    api("/api/patreon/creators/open-folder", { method: "POST", body: JSON.stringify({}) }).catch((e) => showToast(e.message, "err"))
  );
}
