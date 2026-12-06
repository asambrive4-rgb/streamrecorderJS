// 역할: 크롬 확장 프로그램의 탭 스트림/메타데이터 저장소, URL 판별, 배지 및 파일명 정규화 헬퍼 모듈

export const DEFAULT_SERVER_URL = "http://127.0.0.1:8765";
export const STORAGE_KEY_SERVER_URL = "serverUrl";
const STORAGE_KEY_TAB_STREAMS = "tabStreams";
const STORAGE_KEY_META_CACHE = "patreactionMetaCache";
const MAX_STREAMS_PER_TAB = 30;
export const MAX_HOST_URL_CACHE = 120;

export const tabUrlCache = new Map();
let cachedStreamsMap = null;
let cachedMetaStore = null;
let storageQueue = Promise.resolve();

export function enqueueStorageTask(fn) {
  storageQueue = storageQueue.then(fn, fn);
  return storageQueue;
}

function getSessionStore() {
  return chrome.storage.session ?? chrome.storage.local;
}

export function isPatreactionUrl(rawUrl) {
  if (!rawUrl || typeof rawUrl !== "string") return false;
  try {
    const parsed = new URL(rawUrl);
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return false;
    const host = parsed.hostname.toLowerCase();
    return host === "patreaction.com" || host.endsWith(".patreaction.com");
  } catch {
    return false;
  }
}

export function isHostPlayerUrl(rawUrl) {
  if (!rawUrl || typeof rawUrl !== "string") return false;
  try {
    const parsed = new URL(rawUrl);
    const host = parsed.hostname.toLowerCase();
    return host === "host.patreaction.com" || (host.startsWith("host.") && host.endsWith(".patreaction.com"));
  } catch {
    return false;
  }
}

export function getPageRouteKey(rawUrl) {
  try {
    const u = new URL(rawUrl);
    return `${u.origin}${u.pathname}`;
  } catch {
    return rawUrl || "";
  }
}

export function normalizeServerUrl(raw) {
  const trimmed = String(raw || "").trim().replace(/\/+$/, "");
  if (!trimmed) return DEFAULT_SERVER_URL;
  let parsed;
  try {
    parsed = new URL(trimmed);
  } catch {
    throw new Error("유효한 서버 URL 형식이 아닙니다.");
  }
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    throw new Error("http:// 또는 https:// 주소만 지원합니다.");
  }
  return `${parsed.protocol}//${parsed.host}`;
}

export async function getSavedServerUrl() {
  try {
    const res = await chrome.storage.local.get([STORAGE_KEY_SERVER_URL]);
    return normalizeServerUrl(res[STORAGE_KEY_SERVER_URL] || DEFAULT_SERVER_URL);
  } catch {
    return DEFAULT_SERVER_URL;
  }
}

export async function loadTabStreamsMap() {
  if (cachedStreamsMap !== null) return cachedStreamsMap;
  try {
    const store = getSessionStore();
    const res = await store.get([STORAGE_KEY_TAB_STREAMS]);
    const raw = res[STORAGE_KEY_TAB_STREAMS];
    cachedStreamsMap = raw && typeof raw === "object" ? raw : {};
  } catch {
    cachedStreamsMap = {};
  }
  return cachedStreamsMap;
}

export async function saveTabStreamsMap(mapObj) {
  cachedStreamsMap = mapObj;
  try {
    const store = getSessionStore();
    await store.set({ [STORAGE_KEY_TAB_STREAMS]: mapObj });
  } catch {
    // Ignore transient storage errors
  }
}

export async function loadMetaCache() {
  if (cachedMetaStore !== null) return cachedMetaStore;
  try {
    const store = getSessionStore();
    const res = await store.get([STORAGE_KEY_META_CACHE]);
    const raw = res[STORAGE_KEY_META_CACHE];
    if (raw && typeof raw === "object") {
      cachedMetaStore = {
        byTabId: raw.byTabId && typeof raw.byTabId === "object" ? raw.byTabId : {},
        byHostUrl: raw.byHostUrl && typeof raw.byHostUrl === "object" ? raw.byHostUrl : {},
        latest: raw.latest && typeof raw.latest === "object" ? raw.latest : null,
      };
    } else {
      cachedMetaStore = { byTabId: {}, byHostUrl: {}, latest: null };
    }
  } catch {
    cachedMetaStore = { byTabId: {}, byHostUrl: {}, latest: null };
  }
  return cachedMetaStore;
}

export async function saveMetaCache(cacheObj) {
  cachedMetaStore = cacheObj;
  try {
    const store = getSessionStore();
    await store.set({ [STORAGE_KEY_META_CACHE]: cacheObj });
  } catch {
    // Ignore transient storage errors
  }
}

export async function updateBadge(tabId, videoCount) {
  if (!Number.isInteger(tabId) || tabId < 0) return;
  try {
    await chrome.action.setBadgeBackgroundColor({ tabId, color: "#2563eb" });
    await chrome.action.setBadgeText({ tabId, text: videoCount > 0 ? String(videoCount) : "" });
  } catch {
    // Tab may already be closed
  }
}

export function mergeStreams(existingList, newCandidates) {
  const list = Array.isArray(existingList) ? existingList.map((x) => ({ ...x })) : [];
  const now = Date.now();

  for (const cand of newCandidates) {
    if (!cand) continue;
    const exactUrlIdx = list.findIndex((item) => item.url === cand.url);
    if (exactUrlIdx >= 0) {
      const prev = list[exactUrlIdx];
      list[exactUrlIdx] = {
        ...prev,
        ...cand,
        label: cand.label || prev.label || "",
        priority: Math.max(prev.priority || 0, cand.priority || 0),
        detectedAt: now,
      };
      continue;
    }
    const keyIdx = list.findIndex((item) => item.key === cand.key);
    if (keyIdx >= 0) {
      const prev = list[keyIdx];
      list[keyIdx] = {
        ...prev,
        ...cand,
        label: cand.label || prev.label || "",
        priority: Math.max(prev.priority || 0, cand.priority || 0),
        detectedAt: now,
      };
    } else {
      list.push({ ...cand, detectedAt: now });
    }
  }

  list.sort((a, b) => (b.priority - a.priority) || (b.detectedAt - a.detectedAt));
  return list.slice(0, MAX_STREAMS_PER_TAB);
}

export async function isPatreactionTab(tabId, details) {
  const cached = tabUrlCache.get(tabId);
  if (cached) return isPatreactionUrl(cached);

  if (isPatreactionUrl(details?.initiator) || isPatreactionUrl(details?.documentUrl)) {
    return true;
  }

  try {
    const tab = await chrome.tabs.get(tabId);
    if (tab?.url) {
      tabUrlCache.set(tabId, tab.url);
      return isPatreactionUrl(tab.url);
    }
  } catch {
    // Ignore inaccessible tab
  }
  return false;
}

export function sanitizeDownloadFilename(raw) {
  const cleaned = String(raw || "")
    .replace(/[\\/:*?"<>|]/g, "_")
    .replace(/\s+/g, " ")
    .replace(/^\.+|\.+$/g, "")
    .trim();
  return (cleaned || "patreaction_video").slice(0, 100) + ".mp4";
}
