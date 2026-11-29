/* ==========================================================================
   Shared Watchlist Component — Single Source of Truth
   Used by both Recorder WebApp (`webapp/`) & Media Archive WebApp (`media_web/`)
   ========================================================================== */

const FOLDER_COLORS = [
  "#3b82f6", "#8b5cf6", "#ec4899", "#ef4444",
  "#f97316", "#eab308", "#22c55e", "#14b8a6", "#38bdf8", "#94a3b8",
];

const AVATAR_PALETTE = [
  "#3182f6", "#8b5cf6", "#ec4899", "#f04452",
  "#f97316", "#00c471", "#0ea5e9", "#14b8a6",
];

const PLATFORM_META = {
  youtube: { label: "YouTube", badgeClass: "wl-plat-yt", color: "#ff5b5b" },
  patreon: { label: "Patreon", badgeClass: "wl-plat-patreon", color: "#ff6b4a" },
  streamrecorderJS: { label: "녹화", badgeClass: "wl-plat-srjs", color: "#38bdf8" },
  other: { label: "기타", badgeClass: "wl-plat-other", color: "#a78bfa" },
};

const DEFAULT_EMPTY_HINT =
  "위 입력창에 YouTube · Patreon · 녹화 파일 경로를 붙여넣거나 보관함·VOD·Patreon 탭에서 추가해 보세요.";

function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function formatDate(ts) {
  const d = new Date(Number(ts) || Date.now());
  if (Number.isNaN(d.getTime())) return "";
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function normalizeWatchlistState(data) {
  const src = data && typeof data === "object" ? data : {};
  return {
    items: Array.isArray(src.items) ? src.items : [],
    folders: Array.isArray(src.folders) ? src.folders : [],
    streamers: Array.isArray(src.streamers) ? src.streamers : [],
    settings: {
      view: "list",
      sort: "manual",
      auto_add_on_paste: true,
      ...(src.settings && typeof src.settings === "object" ? src.settings : {}),
    },
  };
}

async function defaultApiFetch(path, opts = {}) {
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

function ensureToastStack(toastStackEl = null) {
  if (toastStackEl) return toastStackEl;
  if (typeof document === "undefined" || !document.body) return null;
  let stack = document.body.querySelector(":scope > .wl-toast-stack");
  if (!stack) {
    stack = document.createElement("div");
    stack.className = "wl-toast-stack";
    stack.setAttribute("aria-live", "polite");
    document.body.appendChild(stack);
  }
  return stack;
}

function renderDefaultToast(stack, msg, type = "ok", durationMs = 3000) {
  if (!stack || typeof document === "undefined") return;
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

/**
 * Determine whether an input string represents a local video file or path.
 */
export function isLocalPath(str) {
  const s = String(str || "").trim();
  if (!s || /^https?:\/\//i.test(s)) return false;
  return (
    /^file:\/\//i.test(s) ||
    /^[a-zA-Z]:[\\/]/.test(s) ||
    /^\.?\.?[\\/]/.test(s) ||
    /^recordings[\\/]/i.test(s) ||
    /\.(mp4|mkv|ts|webm|flv|mov|avi|m4v)$/i.test(s)
  );
}

function isLikelyWatchlistInput(str) {
  const s = String(str || "").trim();
  if (!s || /\s/.test(s)) return isLocalPath(s);
  return (
    /^https?:\/\/\S+$/i.test(s) ||
    isLocalPath(s) ||
    /^[a-z0-9.-]+\.[a-z]{2,}(?:[/?#]|$)/i.test(s)
  );
}

/**
 * Copy text using Clipboard API with offscreen textarea fallback for LAN HTTP browsers.
 *
 * @param {string} text
 * @returns {Promise<boolean>}
 */
export async function copyTextWithFallback(text) {
  const str = String(text ?? "");
  if (!str) return false;

  if (typeof navigator !== "undefined" && navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
    try {
      await navigator.clipboard.writeText(str);
      return true;
    } catch {
      // Fall through to execCommand fallback
    }
  }

  if (typeof document === "undefined" || !document.body) return false;
  const ta = document.createElement("textarea");
  ta.value = str;
  ta.setAttribute("readonly", "");
  ta.style.position = "fixed";
  ta.style.left = "-9999px";
  ta.style.top = "-9999px";
  ta.style.opacity = "0";
  document.body.appendChild(ta);

  let ok = false;
  try {
    ta.focus({ preventScroll: true });
    ta.select();
    ta.setSelectionRange(0, str.length);
    ok = document.execCommand("copy");
  } catch {
    ok = false;
  } finally {
    ta.remove();
  }
  return ok;
}

/**
 * Shared helper called by Library, VOD, and Patreon tabs to add items directly.
 */
export async function quickAddToWatchlist(
  { url, title = "", channel = "", platform = "auto", memo = "", thumbnail = "" },
  { apiFetch, showToast } = {}
) {
  if (!url) return null;
  const doApi = typeof apiFetch === "function" ? apiFetch : defaultApiFetch;
  const notify =
    typeof showToast === "function"
      ? showToast
      : (msg, type = "ok") => renderDefaultToast(ensureToastStack(), msg, type);

  try {
    const res = await doApi("/api/watchlist/items", {
      method: "POST",
      body: JSON.stringify({ url, title, channel, platform, memo, thumbnail }),
    });
    notify(`볼 영상에 추가됨: ${(title || url).slice(0, 36)}`, "ok");
    return res.item || null;
  } catch (err) {
    notify(err?.message || "볼 영상 추가 실패", "err");
    return null;
  }
}

function extractYouTubeId(url) {
  try {
    const u = new URL(url);
    const host = u.hostname.replace(/^www\./, "").replace(/^m\./, "");
    if (host === "youtu.be") return u.pathname.slice(1).split("/")[0] || null;
    if (host.includes("youtube.com")) {
      if (u.searchParams.get("v")) return u.searchParams.get("v");
      const m = u.pathname.match(/^\/(shorts|live|embed|v)\/([^/?#]+)/);
      if (m) return m[2];
    }
  } catch {
    // Invalid URL
  }
  return null;
}

function previewParseInput(rawInput) {
  const raw = String(rawInput || "").trim();
  const res = { platform: "other", channel: "", thumbnail: "", isPlaylist: false };
  if (!raw) return res;
  if (isLocalPath(raw)) {
    res.platform = "streamrecorderJS";
    return res;
  }
  let urlStr = raw;
  if (!/^https?:\/\//i.test(urlStr) && /^[a-z0-9.-]+\.[a-z]{2,}/i.test(urlStr)) {
    urlStr = `https://${urlStr}`;
  }
  try {
    const u = new URL(urlStr);
    const host = u.hostname.toLowerCase().replace(/^www\./, "").replace(/^m\./, "");
    const parts = u.pathname.split("/").filter(Boolean);
    if (host === "youtu.be" || host.endsWith("youtube.com")) {
      res.platform = "youtube";
      const vid = extractYouTubeId(urlStr);
      if (parts[0] === "playlist" || u.searchParams.get("list")) res.isPlaylist = true;
      if (vid) res.thumbnail = `https://i.ytimg.com/vi/${vid}/hqdefault.jpg`;
      if (parts[0]?.startsWith("@")) res.channel = decodeURIComponent(parts[0]);
      return res;
    }
    if (host.endsWith("patreon.com")) {
      res.platform = "patreon";
      const reserved = new Set(["posts", "home", "login", "signup", "collection", "collections", "c", "cw"]);
      if ((parts[0] === "c" || parts[0] === "cw") && parts[1]) res.channel = decodeURIComponent(parts[1]);
      else if (parts[0] && !reserved.has(parts[0].toLowerCase())) res.channel = decodeURIComponent(parts[0]);
      if (parts.some((p) => p.toLowerCase() === "collection" || p.toLowerCase() === "collections")) {
        res.isPlaylist = true;
      }
      return res;
    }
    if (
      host.endsWith("twitch.tv") ||
      host.endsWith("chzzk.naver.com") ||
      host.endsWith("sooplive.co.kr") ||
      host.endsWith("kick.com")
    ) {
      res.platform = "streamrecorderJS";
      if (parts[0] && !["videos", "live", "video"].includes(parts[0])) {
        res.channel = decodeURIComponent(parts[0]);
      }
      return res;
    }
  } catch {
    // Ignore parse failure
  }
  return res;
}

function resizeImageFileToDataUrl(file, maxW = 480) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const img = new Image();
      img.onload = () => {
        const scale = Math.min(1, maxW / img.width);
        const w = Math.max(1, Math.round(img.width * scale));
        const h = Math.max(1, Math.round(img.height * scale));
        const canvas = document.createElement("canvas");
        canvas.width = w;
        canvas.height = h;
        canvas.getContext("2d").drawImage(img, 0, 0, w, h);
        resolve(canvas.toDataURL("image/jpeg", 0.82));
      };
      img.onerror = reject;
      img.src = reader.result;
    };
    reader.onerror = reject;
    reader.readAsDataURL(file);
  });
}

function buildShellMarkup() {
  return `
    <div class="wl-shell wl-scope">
      <!-- Compact 1-Row Quick Add Bar -->
      <form id="wlQuickAddForm" class="wl-panel wl-add-card" autocomplete="off">
        <div id="wlSingleAddRow" class="wl-add-main-row">
          <input
            id="wlAddUrlInput"
            class="wl-input wl-url-input"
            type="text"
            placeholder="YouTube · Patreon · 녹화 파일 경로 붙여넣기 (Enter로 바로 추가)"
          />
          <button id="wlPasteAddBtn" class="wl-btn wl-btn-secondary wl-btn-sm" type="button" title="클립보드 링크를 바로 추가">붙여넣기 추가</button>
          <button id="wlAddSubmitBtn" class="wl-btn wl-btn-primary wl-btn-sm" type="submit">추가</button>
          <button id="wlToggleExtraBtn" class="wl-btn wl-btn-ghost wl-btn-sm" type="button" title="세부 입력 및 여러 개 추가">옵션 ▾</button>
        </div>

        <div id="wlBatchAddRow" class="wl-batch-row hidden">
          <textarea
            id="wlBatchUrlInput"
            class="wl-textarea"
            rows="3"
            placeholder="영상 URL이나 파일 경로를 한 줄에 하나씩 붙여넣으세요..."
          ></textarea>
          <div class="wl-batch-foot">
            <button id="wlModeSingleBtn" class="wl-btn wl-btn-ghost wl-btn-xs" type="button">단일 입력으로 전환</button>
            <div class="wl-btn-row">
              <button id="wlBatchPasteBtn" class="wl-btn wl-btn-secondary wl-btn-xs" type="button">클립보드 붙여넣기</button>
              <button id="wlBatchSubmitBtn" class="wl-btn wl-btn-primary wl-btn-xs" type="submit">일괄 추가</button>
            </div>
          </div>
        </div>

        <div id="wlExtraDrawer" class="wl-extra-drawer hidden">
          <div class="wl-extra-grid">
            <input id="wlAddChannelInput" class="wl-input wl-input-sm" type="text" list="wlChannelDatalist" placeholder="스트리머 / 채널 (비우면 자동)" />
            <select id="wlAddFolderSelect" class="wl-select wl-select-sm">
              <option value="">폴더: 미분류</option>
            </select>
            <select id="wlAddPlatformSelect" class="wl-select wl-select-sm">
              <option value="auto">플랫폼 자동 감지</option>
              <option value="youtube">YouTube</option>
              <option value="patreon">Patreon</option>
              <option value="streamrecorderJS">녹화 파일</option>
              <option value="other">기타</option>
            </select>
            <input id="wlAddTitleInput" class="wl-input wl-input-sm" type="text" placeholder="제목 직접 입력 (선택)" />
            <input id="wlAddMemoInput" class="wl-input wl-input-sm" type="text" placeholder="메모 (선택)" />
            <button id="wlModeBatchBtn" class="wl-btn wl-btn-secondary wl-btn-xs" type="button">여러 개 한 번에 추가</button>
          </div>
          <div id="wlDetectPreview" class="wl-detect-preview hidden"></div>
        </div>
        <datalist id="wlChannelDatalist"></datalist>
      </form>

      <!-- Clean Filter & Toolbar Card (Zero Horizontal Scrollbar) -->
      <div class="wl-panel wl-filter-card">
        <div class="wl-filter-top">
          <div class="wl-seg-control" id="wlPlatformFilter" role="tablist" aria-label="플랫폼 필터">
            <button class="wl-seg-btn active" data-wl-plat="all" type="button">전체 <span class="wl-seg-cnt" id="wlCountAll">0</span></button>
            <button class="wl-seg-btn" data-wl-plat="youtube" type="button">YouTube <span class="wl-seg-cnt" id="wlCountYt">0</span></button>
            <button class="wl-seg-btn" data-wl-plat="patreon" type="button">Patreon <span class="wl-seg-cnt" id="wlCountPatreon">0</span></button>
            <button class="wl-seg-btn" data-wl-plat="streamrecorderJS" type="button">녹화 <span class="wl-seg-cnt" id="wlCountSrjs">0</span></button>
            <button class="wl-seg-btn" data-wl-plat="other" type="button">기타 <span class="wl-seg-cnt" id="wlCountOther">0</span></button>
          </div>

          <div class="wl-controls-right">
            <input id="wlSearchInput" class="wl-input wl-input-sm wl-search-input" type="search" placeholder="제목, 채널, 메모 검색" />
            <select id="wlSortSelect" class="wl-select wl-select-sm" title="정렬 방식">
              <option value="manual">수동 순서</option>
              <option value="newest">최신순</option>
              <option value="oldest">오래된순</option>
              <option value="title">제목순</option>
            </select>
            <button id="wlViewToggleBtn" class="wl-btn wl-btn-ghost wl-btn-xs" type="button" title="리스트 / 그리드 전환">그리드</button>
            <button id="wlExportBtn" class="wl-btn wl-btn-ghost wl-btn-xs" type="button" title="JSON 백업 다운로드">백업</button>
            <button id="wlImportBtn" class="wl-btn wl-btn-ghost wl-btn-xs" type="button" title="JSON 가져오기">복원</button>
            <input id="wlImportFileInput" type="file" accept=".json,application/json" style="display:none" />
          </div>
        </div>

        <div class="wl-chip-bar">
          <span class="wl-chip-label">스트리머</span>
          <div id="wlStreamerTabs" class="wl-chip-wrap"></div>
          <button id="wlAddStreamerBtn" class="wl-chip-add" type="button" title="새 스트리머 탭 추가">+ 추가</button>
        </div>

        <div class="wl-chip-bar wl-folder-bar">
          <span class="wl-chip-label">폴더</span>
          <div id="wlFolderChips" class="wl-chip-wrap"></div>
          <button id="wlAddFolderBtn" class="wl-chip-add" type="button" title="새 폴더 만들기">+ 새 폴더</button>
        </div>
      </div>

      <!-- Video List / Grid -->
      <div id="wlVideoList" class="wl-video-list"></div>
    </div>
  `;
}

function buildModalsMarkup() {
  return `
    <!-- Modal: Edit Watchlist Video -->
    <div id="wlEditModalBackdrop" class="wl-modal-backdrop hidden" role="dialog" aria-modal="true" aria-labelledby="wlEditModalTitle">
      <div class="wl-modal-card wl-modal-wide">
        <div class="wl-modal-head">
          <h3 id="wlEditModalTitle" class="wl-modal-title">영상 정보 수정</h3>
          <button class="wl-btn-icon" data-wl-close-modal="wlEditModalBackdrop" type="button" aria-label="닫기">✕</button>
        </div>
        <form id="wlEditVideoForm" autocomplete="off">
          <input id="wlEditId" type="hidden" />
          <div class="wl-form-group">
            <label class="wl-form-label" for="wlEditTitle">제목</label>
            <input id="wlEditTitle" type="text" class="wl-input" required />
          </div>
          <div class="wl-form-group">
            <label class="wl-form-label" for="wlEditUrl">링크 또는 파일 경로</label>
            <div class="wl-input-action-row">
              <input id="wlEditUrl" type="text" class="wl-input" required />
              <button id="wlRefetchMetaBtn" class="wl-btn wl-btn-secondary wl-btn-xs" type="button" title="서버에서 제목·채널·썸네일 다시 수집">↻ 정보 수집</button>
            </div>
          </div>
          <div class="wl-form-grid-2">
            <div class="wl-form-group">
              <label class="wl-form-label" for="wlEditPlatform">플랫폼</label>
              <select id="wlEditPlatform" class="wl-select">
                <option value="youtube">YouTube</option>
                <option value="patreon">Patreon</option>
                <option value="streamrecorderJS">streamrecorderJS</option>
                <option value="other">기타</option>
              </select>
            </div>
            <div class="wl-form-group">
              <label class="wl-form-label" for="wlEditFolder">폴더</label>
              <select id="wlEditFolder" class="wl-select"></select>
            </div>
          </div>
          <div class="wl-form-group">
            <label class="wl-form-label" for="wlEditChannel">스트리머 / 채널명</label>
            <input id="wlEditChannel" type="text" class="wl-input" list="wlChannelDatalist" placeholder="예: @channel 또는 스트리머명" />
          </div>
          <div class="wl-form-group">
            <label class="wl-form-label" for="wlEditThumbnail">썸네일 URL 또는 이미지 (모달에서 Ctrl+V 이미지 붙여넣기 가능)</label>
            <div class="wl-input-action-row">
              <input id="wlEditThumbnail" type="text" class="wl-input" placeholder="https://... 또는 파일 선택" />
              <button id="wlPickThumbBtn" class="wl-btn wl-btn-secondary wl-btn-xs" type="button">🖼 파일</button>
              <input id="wlThumbFileInput" type="file" accept="image/*" style="display:none" />
            </div>
            <img id="wlEditThumbPreview" class="wl-edit-thumb-preview hidden" alt="" />
          </div>
          <div class="wl-form-group">
            <label class="wl-form-label" for="wlEditMemo">메모</label>
            <textarea id="wlEditMemo" class="wl-textarea" rows="2" placeholder="타임스탬프, 보고 싶은 이유 등"></textarea>
          </div>
          <div class="wl-modal-foot">
            <button class="wl-btn wl-btn-ghost wl-btn-sm" data-wl-close-modal="wlEditModalBackdrop" type="button">취소</button>
            <button class="wl-btn wl-btn-primary wl-btn-sm" type="submit">저장</button>
          </div>
        </form>
      </div>
    </div>

    <!-- Modal: Add / Edit Watchlist Folder -->
    <div id="wlFolderModalBackdrop" class="wl-modal-backdrop hidden" role="dialog" aria-modal="true" aria-labelledby="wlFolderModalTitle">
      <div class="wl-modal-card">
        <div class="wl-modal-head">
          <h3 id="wlFolderModalTitle" class="wl-modal-title">새 폴더 만들기</h3>
          <button class="wl-btn-icon" data-wl-close-modal="wlFolderModalBackdrop" type="button" aria-label="닫기">✕</button>
        </div>
        <form id="wlFolderForm" autocomplete="off">
          <input id="wlFolderEditId" type="hidden" />
          <div class="wl-form-group">
            <label class="wl-form-label" for="wlFolderNameInput">폴더 이름</label>
            <input id="wlFolderNameInput" type="text" class="wl-input" placeholder="예: 주말에 볼 것, 꼭 볼 레전드" required />
          </div>
          <div class="wl-form-group">
            <label class="wl-form-label">색상</label>
            <div id="wlFolderColorSwatches" class="wl-color-swatches"></div>
          </div>
          <div class="wl-modal-foot">
            <button class="wl-btn wl-btn-ghost wl-btn-sm" data-wl-close-modal="wlFolderModalBackdrop" type="button">취소</button>
            <button class="wl-btn wl-btn-primary wl-btn-sm" type="submit">저장</button>
          </div>
        </form>
      </div>
    </div>
  `;
}

/**
 * Create a self-contained Watchlist UI & state controller.
 *
 * @param {object} options
 * @param {HTMLElement} options.mountEl
 * @param {HTMLElement} [options.modalMountEl]
 * @param {HTMLElement} [options.toastStackEl]
 * @param {(path: string, opts?: RequestInit) => Promise<any>} [options.api]
 * @param {(msg: string, type?: 'ok' | 'err' | 'warn') => void} [options.showToast]
 * @param {(msg: string, onUndo: () => void | Promise<void>) => void} [options.showUndoToast]
 * @param {(text: string) => Promise<void>} [options.copyText]
 * @param {() => Array<string | { name?: string, id?: string }>} [options.getExtraStreamers]
 * @param {() => boolean} [options.isActive]
 * @param {() => boolean} [options.isBlocked]
 * @param {(item: object) => Promise<void> | void} [options.onOpenLocal]
 * @param {(count: number) => void} [options.onCountChange]
 * @param {string} [options.emptyHint]
 * @param {object} [options.initialData]
 */
export function createWatchlistController(options = {}) {
  const { mountEl } = options;
  if (!mountEl) {
    throw new Error("createWatchlistController requires mountEl");
  }

  const modalMountEl = options.modalMountEl || document.body;
  const api = typeof options.api === "function" ? options.api : defaultApiFetch;
  const isActive = typeof options.isActive === "function" ? options.isActive : () => true;
  const isBlocked = typeof options.isBlocked === "function" ? options.isBlocked : () => false;
  const emptyHint = options.emptyHint || DEFAULT_EMPTY_HINT;

  const getToastStack = () => ensureToastStack(options.toastStackEl || null);

  const showToast =
    typeof options.showToast === "function"
      ? options.showToast
      : (msg, type = "ok") => renderDefaultToast(getToastStack(), msg, type);

  const showUndoToast =
    typeof options.showUndoToast === "function"
      ? options.showUndoToast
      : (message, onUndo) => {
          const stack = getToastStack();
          if (!stack) return;
          const el = document.createElement("div");
          el.className = "wl-toast ok";
          const span = document.createElement("span");
          span.textContent = message;
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = "wl-btn wl-btn-primary wl-btn-xs";
          btn.textContent = "되돌리기";
          btn.onclick = () => {
            onUndo();
            el.remove();
          };
          el.appendChild(span);
          el.appendChild(btn);
          stack.appendChild(el);
          setTimeout(() => {
            if (el.parentNode) el.remove();
          }, 5500);
        };

  const copyText =
    typeof options.copyText === "function"
      ? options.copyText
      : async (text) => {
          const ok = await copyTextWithFallback(text);
          if (ok) showToast(`복사됨: ${text}`, "ok");
          else showToast("복사에 실패했습니다.", "err");
        };

  // Mount HTML & Modals
  mountEl.innerHTML = buildShellMarkup();
  const modalsRoot = document.createElement("div");
  modalsRoot.className = "wl-modals-root";
  modalsRoot.innerHTML = buildModalsMarkup();
  modalMountEl.appendChild(modalsRoot);

  const q = (sel) => mountEl.querySelector(sel);
  const qa = (sel) => Array.from(mountEl.querySelectorAll(sel));
  const qm = (sel) => modalsRoot.querySelector(sel);
  const qam = (sel) => Array.from(modalsRoot.querySelectorAll(sel));

  // Controller State (preserved across setData / SSE updates)
  const cacheKey = typeof options.cacheKey === "string" ? options.cacheKey : "";
  const readCachedState = () => {
    if (!cacheKey || typeof sessionStorage === "undefined") return null;
    try {
      const raw = sessionStorage.getItem(cacheKey);
      if (!raw) return null;
      const parsed = JSON.parse(raw);
      return parsed && typeof parsed === "object" ? normalizeWatchlistState(parsed) : null;
    } catch {
      return null;
    }
  };
  const writeCachedState = (st) => {
    if (!cacheKey || typeof sessionStorage === "undefined") return;
    try {
      sessionStorage.setItem(cacheKey, JSON.stringify(st));
    } catch {}
  };

  let wlState = normalizeWatchlistState(options.initialData);
  let waitingForInitialData = Boolean(options.waitForInitialData) && (wlState.items || []).length === 0;
  if (waitingForInitialData) {
    const cached = readCachedState();
    if (cached) {
      wlState = cached;
      waitingForInitialData = false;
    }
  }
  let lastRenderedSig = "";
  let activePlatform = "all"; // 'all' | 'youtube' | 'patreon' | 'streamrecorderJS' | 'other'
  let activeFolder = "all"; // 'all' | '__none__' | <folderId>
  let activeStreamer = "all"; // 'all' | '__none__' | <name>
  let searchQuery = "";
  let addMode = "single"; // 'single' | 'batch'
  let draggedItemId = null;
  let selectedFolderColor = FOLDER_COLORS[0];
  let destroyed = false;

  // --------------------------------------------------------------------------
  // Filtering & Sorting
  // --------------------------------------------------------------------------
  function getScopeItems() {
    let list = [...(wlState.items || [])];
    if (activePlatform !== "all") {
      list = list.filter((x) => x.platform === activePlatform);
    }
    if (activeFolder === "__none__") {
      list = list.filter((x) => !x.folderId);
    } else if (activeFolder !== "all") {
      list = list.filter((x) => x.folderId === activeFolder);
    }
    return list;
  }

  function getFilteredItems() {
    let list = getScopeItems();

    if (activeStreamer === "__none__") {
      list = list.filter((x) => !(x.channel || "").trim());
    } else if (activeStreamer && activeStreamer !== "all") {
      const targetLower = activeStreamer.toLowerCase();
      list = list.filter((x) => (x.channel || "").trim().toLowerCase() === targetLower);
    }

    const query = searchQuery.trim().toLowerCase();
    if (query) {
      list = list.filter((x) => {
        const folderName = (wlState.folders || []).find((f) => f.id === x.folderId)?.name || "";
        return (
          (x.title || "").toLowerCase().includes(query) ||
          (x.channel || "").toLowerCase().includes(query) ||
          (x.url || "").toLowerCase().includes(query) ||
          (x.memo || "").toLowerCase().includes(query) ||
          folderName.toLowerCase().includes(query)
        );
      });
    }

    const sort = wlState.settings?.sort || "manual";
    if (sort === "manual") list.sort((a, b) => (a.order ?? 0) - (b.order ?? 0));
    else if (sort === "newest") list.sort((a, b) => (b.createdAt || 0) - (a.createdAt || 0));
    else if (sort === "oldest") list.sort((a, b) => (a.createdAt || 0) - (b.createdAt || 0));
    else if (sort === "title") list.sort((a, b) => (a.title || "").localeCompare(b.title || "", "ko"));
    return list;
  }

  // --------------------------------------------------------------------------
  // Modal Helpers
  // --------------------------------------------------------------------------
  function isEditModalOpen() {
    const el = qm("#wlEditModalBackdrop");
    return Boolean(el && !el.classList.contains("hidden"));
  }

  function isFolderModalOpen() {
    const el = qm("#wlFolderModalBackdrop");
    return Boolean(el && !el.classList.contains("hidden"));
  }

  function isModalOpen() {
    return isEditModalOpen() || isFolderModalOpen();
  }

  function closeModals() {
    qm("#wlEditModalBackdrop")?.classList.add("hidden");
    qm("#wlFolderModalBackdrop")?.classList.add("hidden");
  }

  function updateEditThumbPreview(src) {
    const img = qm("#wlEditThumbPreview");
    if (!img) return;
    if (src && src.trim()) {
      img.src = src.trim();
      img.classList.remove("hidden");
    } else {
      img.removeAttribute("src");
      img.classList.add("hidden");
    }
  }

  function syncFolderSelectOptions(selectEl, folders, optsHtml) {
    if (!selectEl) return;
    const expectedValues = ["", ...folders.map((f) => String(f.id))];
    const expectedLabels = ["폴더: 미분류", ...folders.map((f) => String(f.name))];
    const existingOpts = Array.from(selectEl.options);
    const matches =
      existingOpts.length === expectedValues.length &&
      existingOpts.every((opt, i) => opt.value === expectedValues[i] && opt.textContent === expectedLabels[i]);
    if (matches) return;

    const prev = selectEl.value;
    selectEl.innerHTML = optsHtml;
    selectEl.value = folders.some((f) => f.id === prev) ? prev : "";
  }

  function openEditModal(id) {
    const item = (wlState.items || []).find((x) => x.id === id);
    if (!item) return;
    qm("#wlEditId").value = item.id;
    qm("#wlEditTitle").value = item.title || "";
    qm("#wlEditUrl").value = item.url || "";
    qm("#wlEditPlatform").value = item.platform || "other";
    qm("#wlEditChannel").value = item.channel || "";
    qm("#wlEditFolder").value = item.folderId || "";
    qm("#wlEditThumbnail").value = item.thumbnail || "";
    updateEditThumbPreview(item.thumbnail || "");
    qm("#wlEditMemo").value = item.memo || "";
    qm("#wlEditModalBackdrop").classList.remove("hidden");
    setTimeout(() => qm("#wlEditTitle")?.focus(), 40);
  }

  function renderFolderSwatches() {
    const wrap = qm("#wlFolderColorSwatches");
    if (!wrap) return;
    wrap.innerHTML = FOLDER_COLORS.map(
      (c) =>
        `<button type="button" class="wl-color-swatch ${c === selectedFolderColor ? "active" : ""}" style="background:${c}" data-wl-color="${c}" aria-label="${c}"></button>`
    ).join("");
  }

  function openFolderModal(folderId = null) {
    const existing = folderId ? (wlState.folders || []).find((f) => f.id === folderId) : null;
    qm("#wlFolderModalTitle").textContent = existing ? "폴더 수정" : "새 폴더 만들기";
    qm("#wlFolderEditId").value = existing ? existing.id : "";
    qm("#wlFolderNameInput").value = existing ? existing.name : "";
    selectedFolderColor = existing
      ? existing.color
      : FOLDER_COLORS[(wlState.folders || []).length % FOLDER_COLORS.length];
    renderFolderSwatches();
    qm("#wlFolderModalBackdrop").classList.remove("hidden");
    setTimeout(() => qm("#wlFolderNameInput")?.focus(), 40);
  }

  // --------------------------------------------------------------------------
  // Rendering
  // --------------------------------------------------------------------------
  function bindFolderDropTargets() {
    qa("#wlFolderChips [data-wl-drop-folder]").forEach((el) => {
      el.ondragover = (e) => {
        if (!draggedItemId) return;
        e.preventDefault();
        el.classList.add("drop-target");
      };
      el.ondragleave = () => el.classList.remove("drop-target");
      el.ondrop = async (e) => {
        if (!draggedItemId) return;
        e.preventDefault();
        el.classList.remove("drop-target");
        await moveItemToFolder(draggedItemId, el.dataset.wlDropFolder || "");
      };
    });
  }

  function renderFilters() {
    const items = wlState.items || [];
    const folders = wlState.folders || [];

    const setTxt = (sel, val) => {
      const el = q(sel);
      if (el) el.textContent = String(val);
    };
    setTxt("#wlCountAll", items.length);
    setTxt("#wlCountYt", items.filter((x) => x.platform === "youtube").length);
    setTxt("#wlCountPatreon", items.filter((x) => x.platform === "patreon").length);
    setTxt("#wlCountSrjs", items.filter((x) => x.platform === "streamrecorderJS").length);
    setTxt("#wlCountOther", items.filter((x) => x.platform === "other").length);

    qa("#wlPlatformFilter [data-wl-plat]").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.wlPlat === activePlatform);
    });

    const folderBar = q("#wlFolderChips");
    if (folderBar) {
      const chips = [
        `<button class="wl-chip ${activeFolder === "all" ? "active" : ""}" data-wl-folder="all" type="button">전체</button>`,
      ];
      if (folders.length > 0) {
        const unassignedCnt = items.filter((x) => !x.folderId).length;
        chips.push(
          `<button class="wl-chip ${activeFolder === "__none__" ? "active" : ""}" data-wl-folder="__none__" data-wl-drop-folder="" type="button">미분류 <span class="wl-chip-cnt">${unassignedCnt}</span></button>`
        );
        for (const f of folders) {
          const cnt = items.filter((x) => x.folderId === f.id).length;
          chips.push(`
            <span class="wl-chip ${activeFolder === f.id ? "active" : ""}" data-wl-folder="${esc(f.id)}" data-wl-drop-folder="${esc(f.id)}" role="button" tabindex="0">
              <span class="wl-dot" style="background:${esc(f.color)}"></span>
              <span>${esc(f.name)}</span>
              <span class="wl-chip-cnt">${cnt}</span>
              <span class="wl-chip-tools">
                <button class="wl-chip-tool" data-wl-edit-folder="${esc(f.id)}" type="button" title="폴더 수정">✎</button>
                <button class="wl-chip-tool" data-wl-del-folder="${esc(f.id)}" type="button" title="폴더 삭제">✕</button>
              </span>
            </span>`);
        }
      }
      folderBar.innerHTML = chips.join("");
    }

    const optsHtml =
      `<option value="">폴더: 미분류</option>` +
      folders.map((f) => `<option value="${esc(f.id)}">${esc(f.name)}</option>`).join("");
    syncFolderSelectOptions(q("#wlAddFolderSelect"), folders, optsHtml);
    syncFolderSelectOptions(qm("#wlEditFolder"), folders, optsHtml);

    const dl = q("#wlChannelDatalist");
    if (dl) {
      const extra =
        typeof options.getExtraStreamers === "function"
          ? (options.getExtraStreamers() || []).map((s) =>
              typeof s === "string" ? s : s?.name || s?.id || ""
            )
          : [];
      const allNames = new Set([
        ...(wlState.streamers || []),
        ...items.map((x) => (x.channel || "").trim()).filter(Boolean),
        ...extra.map((s) => String(s || "").trim()).filter(Boolean),
      ]);
      dl.innerHTML = [...allNames]
        .sort((a, b) => a.localeCompare(b, "ko"))
        .map((n) => `<option value="${esc(n)}"></option>`)
        .join("");
    }

    bindFolderDropTargets();
  }

  function renderStreamerTabs() {
    const wrap = q("#wlStreamerTabs");
    if (!wrap) return;
    const scopeItems = getScopeItems();

    const counts = new Map();
    const displayNames = new Map();
    for (const s of wlState.streamers || []) {
      const k = String(s || "").trim().toLowerCase();
      if (!k) continue;
      if (!displayNames.has(k)) displayNames.set(k, String(s).trim());
      if (!counts.has(k)) counts.set(k, 0);
    }
    let unassignedCnt = 0;
    for (const it of scopeItems) {
      const ch = (it.channel || "").trim();
      if (!ch) {
        unassignedCnt++;
        continue;
      }
      const k = ch.toLowerCase();
      if (!displayNames.has(k)) displayNames.set(k, ch);
      counts.set(k, (counts.get(k) || 0) + 1);
    }

    const tabs = [
      { key: "all", label: "전체", count: scopeItems.length, editable: false },
      ...[...counts.entries()]
        .sort((a, b) => b[1] - a[1] || displayNames.get(a[0]).localeCompare(displayNames.get(b[0]), "ko"))
        .map(([k, cnt]) => ({ key: displayNames.get(k), label: displayNames.get(k), count: cnt, editable: true })),
    ];
    if (unassignedCnt > 0) {
      tabs.push({ key: "__none__", label: "미지정", count: unassignedCnt, editable: false });
    }

    wrap.innerHTML = tabs
      .map((t) => {
        const isAct =
          activeStreamer === t.key ||
          (t.key !== "all" && t.key !== "__none__" && activeStreamer.toLowerCase() === t.key.toLowerCase());
        const editBtns = t.editable
          ? `<span class="wl-chip-tools">
               <button class="wl-chip-tool" data-wl-rename-streamer="${esc(t.key)}" type="button" title="이름 변경">✎</button>
               <button class="wl-chip-tool" data-wl-del-streamer="${esc(t.key)}" type="button" title="탭 제거">✕</button>
             </span>`
          : "";
        return `
          <span class="wl-chip ${isAct ? "active" : ""}" data-wl-streamer-tab="${esc(t.key)}" role="button" tabindex="0">
            <span>${esc(t.label)}</span>
            <span class="wl-chip-cnt">${t.count}</span>
            ${editBtns}
          </span>`;
      })
      .join("");

    wrap.querySelectorAll("[data-wl-streamer-tab]").forEach((el) => {
      const key = el.dataset.wlStreamerTab;
      if (key === "all") return;
      el.ondragover = (e) => {
        if (!draggedItemId) return;
        e.preventDefault();
        el.classList.add("drop-target");
      };
      el.ondragleave = () => el.classList.remove("drop-target");
      el.ondrop = async (e) => {
        if (!draggedItemId) return;
        e.preventDefault();
        el.classList.remove("drop-target");
        const nextCh = key === "__none__" ? "" : key;
        await moveItemToStreamer(draggedItemId, nextCh);
      };
    });
  }

  function renderVideoList() {
    const listEl = q("#wlVideoList");
    if (!listEl) return;

    const isGrid = wlState.settings?.view === "grid";
    listEl.classList.toggle("grid-view", isGrid);
    const viewBtn = q("#wlViewToggleBtn");
    if (viewBtn) viewBtn.textContent = isGrid ? "리스트" : "그리드";
    const sortSel = q("#wlSortSelect");
    if (sortSel) sortSel.value = wlState.settings?.sort || "manual";

    const filtered = getFilteredItems();

    if (!filtered.length) {
      if (waitingForInitialData) {
        listEl.innerHTML = "";
        return;
      }
      listEl.innerHTML = `
        <div class="wl-panel wl-empty-block">
          <p class="wl-empty-title">표시할 영상이 없습니다</p>
          <p class="wl-empty-sub">${esc(emptyHint)}</p>
        </div>`;
      return;
    }

    listEl.innerHTML = filtered
      .map((item) => {
        const pMeta = PLATFORM_META[item.platform] || PLATFORM_META.other;
        const folder = (wlState.folders || []).find((f) => f.id === item.folderId);
        const isPlaylist = Boolean(item.isPlaylist);
        const plLabel = item.platform === "patreon" ? "컬렉션" : "재생목록";

        const ch = (item.channel || "").trim();
        let avatarColor = AVATAR_PALETTE[0];
        if (ch) {
          let h = 0;
          for (let i = 0; i < ch.length; i++) h = (h * 31 + ch.charCodeAt(i)) >>> 0;
          avatarColor = AVATAR_PALETTE[h % AVATAR_PALETTE.length];
        }
        const initial = ch ? ch.replace(/^@/, "").charAt(0).toUpperCase() : "?";
        const chChip = ch
          ? `<span class="wl-streamer-pill" data-wl-click-ch="${esc(ch)}" title="'${esc(ch)}' 필터">
               <span class="wl-avatar" style="background:${avatarColor}">${esc(initial)}</span>
               <span>${esc(ch)}</span>
             </span>`
          : `<button class="wl-unassigned-btn" data-wl-assign-ch="${esc(item.id)}" type="button">+ 스트리머 지정</button>`;

        const thumbHtml = item.thumbnail
          ? `<img src="${esc(item.thumbnail)}" alt="" loading="lazy" onerror="this.style.display='none'" />`
          : `<div class="wl-thumb-fallback" style="color:${pMeta.color}">${esc(isPlaylist ? plLabel : pMeta.label)}</div>`;

        const refetchBtn = !item.isLocal
          ? `<button class="wl-icon-btn" data-wl-refetch="${esc(item.id)}" type="button" title="제목·썸네일 다시 수집">↻</button>`
          : "";

        return `
          <article class="wl-card" draggable="true" data-wl-id="${esc(item.id)}">
            <div class="wl-drag-handle" title="드래그하여 순서 변경">⋮⋮</div>
            <div class="wl-thumb" data-wl-open="${esc(item.id)}" title="영상 열기">
              ${thumbHtml}
              ${isPlaylist ? `<span class="wl-thumb-tag">${plLabel}</span>` : ""}
            </div>
            <div class="wl-body">
              <div class="wl-meta-row">
                ${chChip}
                <span class="wl-plat-tag ${pMeta.badgeClass}" data-wl-click-plat="${esc(item.platform)}">${esc(pMeta.label)}</span>
                ${isPlaylist ? `<span class="wl-plat-tag wl-plat-pl">${plLabel}</span>` : ""}
                ${folder ? `<span class="wl-folder-tag" data-wl-click-folder="${esc(folder.id)}"><span class="wl-dot" style="background:${esc(folder.color)}"></span>${esc(folder.name)}</span>` : ""}
                <span class="wl-date">${formatDate(item.createdAt)}</span>
              </div>
              <div class="wl-title" data-wl-open="${esc(item.id)}" title="${esc(item.title)}\n${esc(item.url)}">${esc(item.title)}</div>
              ${item.memo ? `<div class="wl-memo">${esc(item.memo)}</div>` : ""}
            </div>
            <div class="wl-actions">
              <div class="wl-sub-actions">
                ${refetchBtn}
                <button class="wl-icon-btn" data-wl-edit="${esc(item.id)}" type="button" title="정보 수정">✎</button>
                <button class="wl-icon-btn" data-wl-copy="${esc(item.id)}" type="button" title="링크 복사">복사</button>
                <button class="wl-icon-btn danger" data-wl-del="${esc(item.id)}" type="button" title="삭제 (되돌리기 가능)">삭제</button>
              </div>
              <button class="wl-btn wl-btn-primary wl-btn-xs wl-open-btn" data-wl-open="${esc(item.id)}" type="button">열기</button>
            </div>
          </article>`;
      })
      .join("");
  }

  function render() {
    if (destroyed) return;
    renderFilters();
    renderStreamerTabs();
    renderVideoList();
    if (typeof options.onCountChange === "function") {
      options.onCountChange((wlState.items || []).length);
    }
  }

  // --------------------------------------------------------------------------
  // Actions
  // --------------------------------------------------------------------------
  async function openWatchlistItem(item) {
    if (!item) return;
    if (item.isLocal || isLocalPath(item.url)) {
      if (typeof options.onOpenLocal === "function") {
        await options.onOpenLocal(item);
      } else {
        try {
          await api("/api/watchlist/open-local", {
            method: "POST",
            body: JSON.stringify({ path: item.url }),
          });
        } catch (err) {
          showToast(err?.message || "로컬 파일을 열지 못했습니다.", "err");
        }
      }
    } else {
      window.open(item.url, "_blank", "noopener,noreferrer");
    }
  }

  async function deleteWatchlistItem(id) {
    const idx = (wlState.items || []).findIndex((x) => x.id === id);
    if (idx === -1) return;
    const target = wlState.items[idx];
    try {
      await api(`/api/watchlist/items/${encodeURIComponent(id)}`, { method: "DELETE" });
      showUndoToast(`'${(target.title || "").slice(0, 26)}' 삭제됨`, async () => {
        try {
          await api("/api/watchlist/items/restore", {
            method: "POST",
            body: JSON.stringify({ item: target, index: idx }),
          });
          showToast("삭제가 취소되었습니다.", "ok");
        } catch (err) {
          showToast(err?.message || "복원에 실패했습니다.", "err");
        }
      });
    } catch (err) {
      showToast(err?.message || "삭제에 실패했습니다.", "err");
    }
  }

  async function moveItemToFolder(itemId, folderId) {
    try {
      await api(`/api/watchlist/items/${encodeURIComponent(itemId)}`, {
        method: "PUT",
        body: JSON.stringify({ folderId }),
      });
      const fName = folderId
        ? wlState.folders.find((f) => f.id === folderId)?.name || "폴더"
        : "미분류";
      showToast(`'${fName}'(으)로 이동했습니다.`, "ok");
    } catch (err) {
      showToast(err?.message || "폴더 이동에 실패했습니다.", "err");
    }
  }

  async function moveItemToStreamer(itemId, channel) {
    try {
      await api(`/api/watchlist/items/${encodeURIComponent(itemId)}`, {
        method: "PUT",
        body: JSON.stringify({ channel }),
      });
      showToast(channel ? `'${channel}' 탭으로 이동했습니다.` : "'미지정'으로 이동했습니다.", "ok");
    } catch (err) {
      showToast(err?.message || "스트리머 이동에 실패했습니다.", "err");
    }
  }

  // --------------------------------------------------------------------------
  // Event Binding
  // --------------------------------------------------------------------------
  const ac = new AbortController();
  const { signal } = ac;

  // Platform filter
  q("#wlPlatformFilter")?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-wl-plat]");
    if (!btn) return;
    activePlatform = btn.dataset.wlPlat || "all";
    render();
  });

  // Folder chips (click + Enter/Space keyboard access)
  const folderBar = q("#wlFolderChips");
  folderBar?.addEventListener("click", async (e) => {
    const editBtn = e.target.closest("[data-wl-edit-folder]");
    if (editBtn) {
      e.stopPropagation();
      openFolderModal(editBtn.dataset.wlEditFolder);
      return;
    }
    const delBtn = e.target.closest("[data-wl-del-folder]");
    if (delBtn) {
      e.stopPropagation();
      const fid = delBtn.dataset.wlDelFolder;
      const f = (wlState.folders || []).find((x) => x.id === fid);
      if (!f || !confirm(`'${f.name}' 폴더를 삭제할까요?\n(안의 영상은 미분류로 이동합니다.)`)) return;
      try {
        await api(`/api/watchlist/folders/${encodeURIComponent(fid)}`, { method: "DELETE" });
        if (activeFolder === fid) activeFolder = "all";
        showToast(`'${f.name}' 폴더가 삭제되었습니다.`, "ok");
      } catch (err) {
        showToast(err?.message || "폴더 삭제에 실패했습니다.", "err");
      }
      return;
    }
    const chip = e.target.closest("[data-wl-folder]");
    if (!chip) return;
    activeFolder = chip.dataset.wlFolder || "all";
    render();
  });

  folderBar?.addEventListener("keydown", (e) => {
    if (e.key !== "Enter" && e.key !== " ") return;
    const chip = e.target.closest("[data-wl-folder]");
    if (!chip || e.target !== chip) return;
    e.preventDefault();
    activeFolder = chip.dataset.wlFolder || "all";
    render();
  });

  // Streamer chips (click + Enter/Space keyboard access)
  const streamerWrap = q("#wlStreamerTabs");
  streamerWrap?.addEventListener("click", async (e) => {
    const renBtn = e.target.closest("[data-wl-rename-streamer]");
    if (renBtn) {
      e.stopPropagation();
      const oldName = renBtn.dataset.wlRenameStreamer;
      const next = prompt(`'${oldName}' 스트리머 이름을 무엇으로 변경할까요?`, oldName);
      if (!next || !next.trim() || next.trim() === oldName) return;
      try {
        const res = await api("/api/watchlist/streamers/rename", {
          method: "PUT",
          body: JSON.stringify({ old_name: oldName, new_name: next.trim() }),
        });
        if (activeStreamer.toLowerCase() === oldName.toLowerCase()) activeStreamer = next.trim();
        showToast(`'${oldName}' → '${next.trim()}' (${res.count || 0}개 변경됨)`, "ok");
      } catch (err) {
        showToast(err?.message || "이름 변경에 실패했습니다.", "err");
      }
      return;
    }
    const delBtn = e.target.closest("[data-wl-del-streamer]");
    if (delBtn) {
      e.stopPropagation();
      const name = delBtn.dataset.wlDelStreamer;
      if (!confirm(`'${name}' 스트리머 탭을 제거할까요? (영상은 삭제되지 않고 미지정으로 이동합니다.)`)) return;
      try {
        await api(`/api/watchlist/streamers/${encodeURIComponent(name)}`, { method: "DELETE" });
        if (activeStreamer.toLowerCase() === name.toLowerCase()) activeStreamer = "all";
        showToast(`'${name}' 탭이 제거되었습니다.`, "ok");
      } catch (err) {
        showToast(err?.message || "스트리머 탭 제거에 실패했습니다.", "err");
      }
      return;
    }
    const tab = e.target.closest("[data-wl-streamer-tab]");
    if (!tab) return;
    activeStreamer = tab.dataset.wlStreamerTab || "all";
    render();
  });

  streamerWrap?.addEventListener("keydown", (e) => {
    if (e.key !== "Enter" && e.key !== " ") return;
    const chip = e.target.closest("[data-wl-streamer-tab]");
    if (!chip || e.target !== chip) return;
    e.preventDefault();
    activeStreamer = chip.dataset.wlStreamerTab || "all";
    render();
  });

  q("#wlAddStreamerBtn")?.addEventListener("click", async () => {
    const raw = prompt("새로 만들 스트리머(채널) 탭 이름을 입력하세요:");
    if (!raw || !raw.trim()) return;
    try {
      const res = await api("/api/watchlist/streamers", {
        method: "POST",
        body: JSON.stringify({ name: raw.trim() }),
      });
      activeStreamer = res.name || raw.trim();
      showToast(`'${activeStreamer}' 탭이 추가되었습니다.`, "ok");
    } catch (err) {
      showToast(err?.message || "스트리머 추가에 실패했습니다.", "err");
    }
  });

  // Add mode switch
  const setMode = (m) => {
    addMode = m;
    q("#wlSingleAddRow")?.classList.toggle("hidden", m !== "single");
    q("#wlBatchAddRow")?.classList.toggle("hidden", m !== "batch");
  };
  q("#wlModeSingleBtn")?.addEventListener("click", () => setMode("single"));
  q("#wlModeBatchBtn")?.addEventListener("click", () => {
    setMode("batch");
    q("#wlBatchUrlInput")?.focus();
  });

  q("#wlToggleExtraBtn")?.addEventListener("click", () => {
    const drawer = q("#wlExtraDrawer");
    if (!drawer) return;
    const hidden = drawer.classList.toggle("hidden");
    const toggleBtn = q("#wlToggleExtraBtn");
    if (toggleBtn) toggleBtn.textContent = hidden ? "옵션 ▾" : "옵션 ▴";
  });

  // Live detect preview
  q("#wlAddUrlInput")?.addEventListener("input", (e) => {
    const val = e.target.value.trim();
    const preview = q("#wlDetectPreview");
    if (!preview) return;
    if (!val) {
      preview.classList.add("hidden");
      preview.innerHTML = "";
      return;
    }
    const p = previewParseInput(val);
    const meta = PLATFORM_META[p.platform] || PLATFORM_META.other;
    const plTxt = p.isPlaylist ? ` · ${p.platform === "patreon" ? "컬렉션" : "재생목록"}` : "";
    const chTxt = p.channel ? ` · ${esc(p.channel)}` : "";
    preview.innerHTML = `자동 감지: <strong style="color:${meta.color}">${esc(meta.label)}</strong>${plTxt}${chTxt}`;
    preview.classList.remove("hidden");
  });

  // Paste & Add (with graceful fallback on non-HTTPS LAN HTTP browsers)
  q("#wlPasteAddBtn")?.addEventListener("click", async () => {
    const urlInput = q("#wlAddUrlInput");
    if (!navigator.clipboard || typeof navigator.clipboard.readText !== "function") {
      urlInput?.focus();
      showToast("HTTP 환경에서는 클립보드 읽기가 제한됩니다. 입력창을 길게 눌러 붙여넣기 해주세요.", "warn");
      return;
    }
    try {
      const text = ((await navigator.clipboard.readText()) || "").trim();
      if (!text) {
        showToast("클립보드가 비어 있습니다.", "warn");
        return;
      }
      const lines = text.split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
      const fallbackCh =
        q("#wlAddChannelInput").value.trim() ||
        (activeStreamer !== "all" && activeStreamer !== "__none__" ? activeStreamer : "");
      const folderId =
        q("#wlAddFolderSelect").value ||
        (activeFolder !== "all" && activeFolder !== "__none__" ? activeFolder : "");
      const platform = q("#wlAddPlatformSelect").value;
      if (lines.length > 1) {
        await api("/api/watchlist/items", {
          method: "POST",
          body: JSON.stringify({
            items: lines.map((url) => ({ url, channel: fallbackCh, folderId, platform })),
          }),
        });
        showToast(`클립보드에서 ${lines.length}개 영상을 추가했습니다.`, "ok");
      } else {
        await api("/api/watchlist/items", {
          method: "POST",
          body: JSON.stringify({
            url: lines[0],
            title: q("#wlAddTitleInput").value.trim(),
            channel: fallbackCh,
            folderId,
            platform,
            memo: q("#wlAddMemoInput").value.trim(),
          }),
        });
        q("#wlAddTitleInput").value = "";
        q("#wlAddMemoInput").value = "";
        showToast("클립보드 링크를 추가했습니다.", "ok");
      }
    } catch {
      urlInput?.focus();
      showToast("클립보드 권한이 필요합니다. 입력창에 직접 붙여넣기 해주세요.", "warn");
    }
  });

  q("#wlBatchPasteBtn")?.addEventListener("click", async () => {
    const ta = q("#wlBatchUrlInput");
    if (!navigator.clipboard || typeof navigator.clipboard.readText !== "function") {
      ta?.focus();
      showToast("HTTP 환경에서는 클립보드 읽기가 제한됩니다. 입력창에 직접 붙여넣기 해주세요.", "warn");
      return;
    }
    try {
      const text = ((await navigator.clipboard.readText()) || "").trim();
      if (!text) {
        showToast("클립보드가 비어 있습니다.", "warn");
        return;
      }
      if (ta) {
        ta.value = ta.value ? `${ta.value}\n${text}` : text;
        ta.focus();
      }
    } catch {
      ta?.focus();
      showToast("클립보드 권한이 필요합니다. 입력창에 직접 붙여넣기 해주세요.", "warn");
    }
  });

  // Shared Quick Add Helpers
  const isAutoAddOnPasteEnabled = () => wlState.settings?.auto_add_on_paste !== false;

  const getQuickAddContext = () => ({
    channel:
      q("#wlAddChannelInput")?.value.trim() ||
      (activeStreamer !== "all" && activeStreamer !== "__none__" ? activeStreamer : ""),
    folderId:
      q("#wlAddFolderSelect")?.value ||
      (activeFolder !== "all" && activeFolder !== "__none__" ? activeFolder : ""),
    platform: q("#wlAddPlatformSelect")?.value || "auto",
    memo: q("#wlAddMemoInput")?.value.trim() || "",
  });

  const resetQuickAddInputs = () => {
    if (q("#wlAddUrlInput")) q("#wlAddUrlInput").value = "";
    if (q("#wlBatchUrlInput")) q("#wlBatchUrlInput").value = "";
    if (q("#wlAddTitleInput")) q("#wlAddTitleInput").value = "";
    if (q("#wlAddChannelInput")) q("#wlAddChannelInput").value = "";
    if (q("#wlAddMemoInput")) q("#wlAddMemoInput").value = "";
    if (q("#wlAddPlatformSelect")) q("#wlAddPlatformSelect").value = "auto";
    q("#wlDetectPreview")?.classList.add("hidden");
  };

  async function submitQuickAddBatch(lines, { fromPaste = false } = {}) {
    if (!lines.length) return;
    const ctxOpts = getQuickAddContext();
    try {
      await api("/api/watchlist/items", {
        method: "POST",
        body: JSON.stringify({
          items: lines.map((url) => ({ url, ...ctxOpts })),
        }),
      });
      resetQuickAddInputs();
      setMode("single");
      showToast(
        fromPaste ? `붙여넣은 ${lines.length}개 영상을 즉시 추가했습니다.` : `${lines.length}개 영상을 일괄 추가했습니다.`,
        "ok"
      );
    } catch (err) {
      showToast(err?.message || "추가에 실패했습니다.", "err");
    }
  }

  async function submitQuickAddSingle(url, { fromPaste = false } = {}) {
    const cleanUrl = String(url || "").trim();
    if (!cleanUrl) return;
    const ctxOpts = getQuickAddContext();
    try {
      await api("/api/watchlist/items", {
        method: "POST",
        body: JSON.stringify({
          url: cleanUrl,
          title: q("#wlAddTitleInput")?.value.trim() || "",
          ...ctxOpts,
        }),
      });
      resetQuickAddInputs();
      showToast(fromPaste ? "붙여넣은 링크가 즉시 추가되었습니다." : "목록에 추가되었습니다.", "ok");
      q("#wlAddUrlInput")?.focus();
    } catch (err) {
      showToast(err?.message || "추가에 실패했습니다.", "err");
    }
  }

  // Auto-add immediately when pasting valid URL(s)/path(s) directly into the add inputs
  q("#wlAddUrlInput")?.addEventListener("paste", (e) => {
    if (!isAutoAddOnPasteEnabled()) return;
    const urlInput = q("#wlAddUrlInput");
    const pasted = (e.clipboardData?.getData("text") || "").trim();
    if (!pasted) return;
    const lines = pasted.split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
    if (!lines.length || !lines.every(isLikelyWatchlistInput)) return;
    const selLen = Math.abs((urlInput.selectionEnd || 0) - (urlInput.selectionStart || 0));
    if (urlInput.value.trim() && selLen < urlInput.value.length) return;
    e.preventDefault();
    if (lines.length > 1) {
      submitQuickAddBatch(lines, { fromPaste: true });
    } else {
      submitQuickAddSingle(lines[0], { fromPaste: true });
    }
  });

  q("#wlBatchUrlInput")?.addEventListener("paste", (e) => {
    if (!isAutoAddOnPasteEnabled()) return;
    const ta = q("#wlBatchUrlInput");
    const pasted = (e.clipboardData?.getData("text") || "").trim();
    if (!pasted) return;
    const lines = pasted.split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
    if (!lines.length || !lines.every(isLikelyWatchlistInput)) return;
    const selLen = Math.abs((ta.selectionEnd || 0) - (ta.selectionStart || 0));
    if (ta.value.trim() && selLen < ta.value.length) return;
    e.preventDefault();
    submitQuickAddBatch(lines, { fromPaste: true });
  });

  // Submit Quick Add
  q("#wlQuickAddForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (addMode === "batch") {
      const lines = (q("#wlBatchUrlInput")?.value || "").split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
      if (!lines.length) {
        q("#wlBatchUrlInput")?.focus();
        return;
      }
      await submitQuickAddBatch(lines, { fromPaste: false });
    } else {
      const url = (q("#wlAddUrlInput")?.value || "").trim();
      if (!url) {
        q("#wlAddUrlInput")?.focus();
        return;
      }
      await submitQuickAddSingle(url, { fromPaste: false });
    }
  });

  // Video list click delegation & drag-and-drop
  const listEl = q("#wlVideoList");
  listEl?.addEventListener("click", async (e) => {
    const openEl = e.target.closest("[data-wl-open]");
    if (openEl) {
      const item = (wlState.items || []).find((x) => x.id === openEl.dataset.wlOpen);
      openWatchlistItem(item);
      return;
    }
    const delEl = e.target.closest("[data-wl-del]");
    if (delEl) {
      deleteWatchlistItem(delEl.dataset.wlDel);
      return;
    }
    const editEl = e.target.closest("[data-wl-edit]");
    if (editEl) {
      openEditModal(editEl.dataset.wlEdit);
      return;
    }
    const copyEl = e.target.closest("[data-wl-copy]");
    if (copyEl) {
      const item = (wlState.items || []).find((x) => x.id === copyEl.dataset.wlCopy);
      if (item) copyText(item.url);
      return;
    }
    const refetchEl = e.target.closest("[data-wl-refetch]");
    if (refetchEl) {
      const id = refetchEl.dataset.wlRefetch;
      refetchEl.disabled = true;
      showToast("제목·썸네일을 수집하는 중...", "ok");
      try {
        const res = await api(`/api/watchlist/items/${encodeURIComponent(id)}/refetch`, { method: "POST" });
        if (res.meta) showToast("제목·썸네일을 업데이트했습니다.", "ok");
        else showToast("수집 가능한 정보를 찾지 못했습니다.", "warn");
      } catch (err) {
        showToast(err?.message || "수집에 실패했습니다.", "err");
      } finally {
        refetchEl.disabled = false;
      }
      return;
    }
    const chEl = e.target.closest("[data-wl-click-ch]");
    if (chEl) {
      activeStreamer = chEl.dataset.wlClickCh;
      render();
      return;
    }
    const assignEl = e.target.closest("[data-wl-assign-ch]");
    if (assignEl) {
      openEditModal(assignEl.dataset.wlAssignCh);
      setTimeout(() => qm("#wlEditChannel")?.focus(), 50);
      return;
    }
    const platEl = e.target.closest("[data-wl-click-plat]");
    if (platEl) {
      activePlatform = platEl.dataset.wlClickPlat;
      render();
      return;
    }
    const foldEl = e.target.closest("[data-wl-click-folder]");
    if (foldEl) {
      activeFolder = foldEl.dataset.wlClickFolder;
      render();
    }
  });

  // Drag & Drop reordering on cards
  listEl?.addEventListener("dragstart", (e) => {
    const card = e.target.closest(".wl-card[data-wl-id]");
    if (!card) return;
    draggedItemId = card.dataset.wlId;
    card.classList.add("dragging");
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData("text/plain", draggedItemId);
  });
  listEl?.addEventListener("dragend", () => {
    draggedItemId = null;
    qa(".wl-card.dragging, .wl-card.drag-over-top, .wl-card.drag-over-bottom, .drop-target").forEach((el) => {
      el.classList.remove("dragging", "drag-over-top", "drag-over-bottom", "drop-target");
    });
  });
  listEl?.addEventListener("dragover", (e) => {
    const card = e.target.closest(".wl-card[data-wl-id]");
    if (!card || !draggedItemId || draggedItemId === card.dataset.wlId) return;
    e.preventDefault();
    const rect = card.getBoundingClientRect();
    const isTop = e.clientY < rect.top + rect.height / 2;
    card.classList.toggle("drag-over-top", isTop);
    card.classList.toggle("drag-over-bottom", !isTop);
  });
  listEl?.addEventListener("dragleave", (e) => {
    const card = e.target.closest(".wl-card[data-wl-id]");
    if (card) card.classList.remove("drag-over-top", "drag-over-bottom");
  });
  listEl?.addEventListener("drop", async (e) => {
    const card = e.target.closest(".wl-card[data-wl-id]");
    if (!card || !draggedItemId || draggedItemId === card.dataset.wlId) return;
    e.preventDefault();
    const rect = card.getBoundingClientRect();
    const insertBefore = e.clientY < rect.top + rect.height / 2;
    const src = draggedItemId;
    const tgt = card.dataset.wlId;
    card.classList.remove("drag-over-top", "drag-over-bottom");
    try {
      await api("/api/watchlist/items/reorder", {
        method: "POST",
        body: JSON.stringify({ source_id: src, target_id: tgt, insert_before: insertBefore }),
      });
    } catch (err) {
      showToast(err?.message || "순서 변경에 실패했습니다.", "err");
    }
  });

  // Search, Sort, View
  q("#wlSearchInput")?.addEventListener("input", (e) => {
    searchQuery = e.target.value;
    renderVideoList();
  });
  q("#wlSortSelect")?.addEventListener("change", async (e) => {
    try {
      await api("/api/watchlist/settings", {
        method: "POST",
        body: JSON.stringify({ sort: e.target.value }),
      });
    } catch (err) {
      showToast(err?.message || "정렬 설정 실패", "err");
    }
  });
  q("#wlViewToggleBtn")?.addEventListener("click", async () => {
    const cur = wlState.settings?.view || "list";
    try {
      await api("/api/watchlist/settings", {
        method: "POST",
        body: JSON.stringify({ view: cur === "grid" ? "list" : "grid" }),
      });
    } catch (err) {
      showToast(err?.message || "보기 전환 실패", "err");
    }
  });

  // Export / Import JSON
  q("#wlExportBtn")?.addEventListener("click", () => {
    const blob = new Blob([JSON.stringify(wlState, null, 2)], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `볼_영상_목록_백업_${formatDate(Date.now())}.json`;
    a.click();
    URL.revokeObjectURL(a.href);
    showToast("JSON 백업 파일이 다운로드되었습니다.", "ok");
  });

  q("#wlImportBtn")?.addEventListener("click", () => q("#wlImportFileInput")?.click());
  q("#wlImportFileInput")?.addEventListener("change", async (e) => {
    const f = e.target.files?.[0];
    e.target.value = "";
    if (!f) return;
    try {
      const parsed = JSON.parse(await f.text());
      if (!Array.isArray(parsed.items)) throw new Error("올바른 볼 영상 백업 JSON이 아닙니다.");
      const existingCnt = (wlState.items || []).length;
      let mode = "replace";
      if (existingCnt > 0) {
        const merge = confirm(
          `현재 목록(${existingCnt}개)에 가져올 파일(${parsed.items.length}개)을 병합할까요?\n\n[확인] 병합 / [취소] 덮어쓰기 선택`
        );
        if (merge) mode = "merge";
        else if (!confirm(`기존 목록(${existingCnt}개)을 완전히 덮어쓸까요?`)) return;
      }
      const res = await api("/api/watchlist/import", {
        method: "POST",
        body: JSON.stringify({ data: parsed, mode }),
      });
      showToast(`${res.imported}개 영상을 가져왔습니다. (총 ${res.total}개)`, "ok");
    } catch (err) {
      showToast(err?.message || "JSON 가져오기에 실패했습니다.", "err");
    }
  });

  // Edit Modal Events
  qm("#wlEditThumbnail")?.addEventListener("input", (e) => updateEditThumbPreview(e.target.value));
  qm("#wlPickThumbBtn")?.addEventListener("click", () => qm("#wlThumbFileInput")?.click());
  qm("#wlThumbFileInput")?.addEventListener("change", async (e) => {
    const f = e.target.files?.[0];
    e.target.value = "";
    if (!f) return;
    try {
      const dataUrl = await resizeImageFileToDataUrl(f);
      qm("#wlEditThumbnail").value = dataUrl;
      updateEditThumbPreview(dataUrl);
      showToast("썸네일 이미지가 적용되었습니다.", "ok");
    } catch {
      showToast("이미지를 불러오지 못했습니다.", "err");
    }
  });

  qm("#wlRefetchMetaBtn")?.addEventListener("click", async () => {
    const url = qm("#wlEditUrl").value.trim();
    const platform = qm("#wlEditPlatform").value;
    if (!url) return;
    showToast("서버에서 제목·썸네일을 수집하는 중...", "ok");
    try {
      const res = await api("/api/watchlist/metadata", {
        method: "POST",
        body: JSON.stringify({ url, platform }),
      });
      const m = res.meta;
      if (m) {
        if (m.title) qm("#wlEditTitle").value = m.title;
        if (m.channel) qm("#wlEditChannel").value = m.channel;
        if (m.thumbnail) {
          qm("#wlEditThumbnail").value = m.thumbnail;
          updateEditThumbPreview(m.thumbnail);
        }
        showToast("제목·썸네일을 불러왔습니다.", "ok");
      } else {
        showToast("자동 수집된 정보가 없습니다.", "warn");
      }
    } catch (err) {
      showToast(err?.message || "정보 수집에 실패했습니다.", "err");
    }
  });

  qm("#wlEditVideoForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const id = qm("#wlEditId").value;
    try {
      await api(`/api/watchlist/items/${encodeURIComponent(id)}`, {
        method: "PUT",
        body: JSON.stringify({
          title: qm("#wlEditTitle").value.trim(),
          url: qm("#wlEditUrl").value.trim(),
          platform: qm("#wlEditPlatform").value,
          channel: qm("#wlEditChannel").value.trim(),
          folderId: qm("#wlEditFolder").value,
          thumbnail: qm("#wlEditThumbnail").value.trim(),
          memo: qm("#wlEditMemo").value.trim(),
        }),
      });
      closeModals();
      showToast("수정 사항이 저장되었습니다.", "ok");
    } catch (err) {
      showToast(err?.message || "저장에 실패했습니다.", "err");
    }
  });

  // Folder Modal Events
  q("#wlAddFolderBtn")?.addEventListener("click", () => openFolderModal(null));
  qm("#wlFolderColorSwatches")?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-wl-color]");
    if (!btn) return;
    selectedFolderColor = btn.dataset.wlColor;
    renderFolderSwatches();
  });
  qm("#wlFolderForm")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const editId = qm("#wlFolderEditId").value;
    const name = qm("#wlFolderNameInput").value.trim();
    if (!name) return;
    try {
      if (editId) {
        await api(`/api/watchlist/folders/${encodeURIComponent(editId)}`, {
          method: "PUT",
          body: JSON.stringify({ name, color: selectedFolderColor }),
        });
      } else {
        await api("/api/watchlist/folders", {
          method: "POST",
          body: JSON.stringify({ name, color: selectedFolderColor }),
        });
      }
      closeModals();
    } catch (err) {
      showToast(err?.message || "폴더 저장에 실패했습니다.", "err");
    }
  });

  qam("[data-wl-close-modal]").forEach((btn) => {
    btn.addEventListener("click", () => {
      qm(`#${btn.dataset.wlCloseModal}`)?.classList.add("hidden");
    });
  });
  ["#wlEditModalBackdrop", "#wlFolderModalBackdrop"].forEach((sel) => {
    qm(sel)?.addEventListener("click", (e) => {
      if (e.target === qm(sel)) qm(sel).classList.add("hidden");
    });
  });

  // Escape key closes open watchlist modals (when not blocked by e.g. fullscreen media player)
  if (typeof document !== "undefined") {
    document.addEventListener(
      "keydown",
      (e) => {
        if (e.key !== "Escape") return;
        if (isBlocked()) return;
        if (isModalOpen()) {
          e.preventDefault();
          closeModals();
        }
      },
      { signal }
    );
  }

  // Global paste handling (guarded by isBlocked(), isActive(), activeElement, and modal state)
  if (typeof window !== "undefined") {
    window.addEventListener(
      "paste",
      async (e) => {
        if (isBlocked()) return;

        if (isEditModalOpen()) {
          const items = [...(e.clipboardData?.items || [])];
          const imgItem = items.find((it) => it.type && it.type.startsWith("image/"));
          if (imgItem) {
            e.preventDefault();
            const file = imgItem.getAsFile();
            if (file) {
              try {
                const dataUrl = await resizeImageFileToDataUrl(file);
                qm("#wlEditThumbnail").value = dataUrl;
                updateEditThumbPreview(dataUrl);
                showToast("클립보드 이미지가 썸네일로 적용되었습니다.", "ok");
              } catch {
                showToast("이미지 붙여넣기 실패", "err");
              }
            }
            return;
          }
        }

        if (!isActive()) return;

        const activeEl = document.activeElement;
        const tag = (activeEl?.tagName || "").toUpperCase();
        if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || activeEl?.isContentEditable) return;
        if (activeEl?.closest(".wl-modal-backdrop, .modal-backdrop") || isModalOpen()) return;

        const text = (e.clipboardData?.getData("text") || "").trim();
        if (!text) return;
        e.preventDefault();
        const lines = text.split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
        if (isAutoAddOnPasteEnabled() && lines.length && lines.every(isLikelyWatchlistInput)) {
          if (lines.length > 1) {
            await submitQuickAddBatch(lines, { fromPaste: true });
          } else {
            await submitQuickAddSingle(lines[0], { fromPaste: true });
          }
          return;
        }
        if (lines.length > 1) {
          setMode("batch");
          const batchEl = q("#wlBatchUrlInput");
          if (batchEl) batchEl.value = lines.join("\n");
          showToast(`${lines.length}개 링크가 입력되었습니다. 일괄 추가를 눌러주세요.`, "ok");
        } else {
          setMode("single");
          const urlInput = q("#wlAddUrlInput");
          if (urlInput) {
            urlInput.value = lines[0];
            urlInput.dispatchEvent(new Event("input"));
            urlInput.focus();
          }
          showToast("링크가 입력되었습니다. Enter를 누르면 바로 추가됩니다.", "ok");
        }
      },
      { signal }
    );
  }

  // Initial render
  render();
  if (!waitingForInitialData) {
    lastRenderedSig = JSON.stringify(wlState);
  }

  return {
    setData(nextState) {
      const normalized = normalizeWatchlistState(nextState);
      const nextSig = JSON.stringify(normalized);
      const wasWaiting = waitingForInitialData;
      waitingForInitialData = false;
      wlState = normalized;
      writeCachedState(normalized);
      if (!wasWaiting && nextSig === lastRenderedSig) {
        return;
      }
      lastRenderedSig = nextSig;
      render();
    },
    getData() {
      return wlState;
    },
    render,
    closeModals,
    isModalOpen,
    destroy() {
      if (destroyed) return;
      destroyed = true;
      ac.abort();
      modalsRoot.remove();
      mountEl.innerHTML = "";
    },
  };
}
