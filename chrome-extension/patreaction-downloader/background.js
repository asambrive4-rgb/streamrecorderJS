import {
  DEFAULT_REFERER,
  classifyStreamCandidate,
  formatAutoFilenameTitle,
  groupStreamsByVideo,
  parseCreatorAndTitle,
} from "./stream_utils.js";

const DEFAULT_SERVER_URL = "http://127.0.0.1:8765";
const STORAGE_KEY_TAB_STREAMS = "tabStreams";
const STORAGE_KEY_META_CACHE = "patreactionMetaCache";
const STORAGE_KEY_SERVER_URL = "serverUrl";
const MAX_STREAMS_PER_TAB = 30;
const MAX_HOST_URL_CACHE = 120;

const tabUrlCache = new Map();
let cachedStreamsMap = null;
let cachedMetaStore = null;
let storageQueue = Promise.resolve();

function enqueueStorageTask(fn) {
  storageQueue = storageQueue.then(fn, fn);
  return storageQueue;
}

function getSessionStore() {
  return chrome.storage.session ?? chrome.storage.local;
}

function isPatreactionUrl(rawUrl) {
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

function isHostPlayerUrl(rawUrl) {
  if (!rawUrl || typeof rawUrl !== "string") return false;
  try {
    const parsed = new URL(rawUrl);
    const host = parsed.hostname.toLowerCase();
    return host === "host.patreaction.com" || (host.startsWith("host.") && host.endsWith(".patreaction.com"));
  } catch {
    return false;
  }
}

function getPageRouteKey(rawUrl) {
  try {
    const u = new URL(rawUrl);
    return `${u.origin}${u.pathname}`;
  } catch {
    return rawUrl || "";
  }
}

function normalizeServerUrl(raw) {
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

async function getSavedServerUrl() {
  try {
    const res = await chrome.storage.local.get([STORAGE_KEY_SERVER_URL]);
    return normalizeServerUrl(res[STORAGE_KEY_SERVER_URL] || DEFAULT_SERVER_URL);
  } catch {
    return DEFAULT_SERVER_URL;
  }
}

async function loadTabStreamsMap() {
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

async function saveTabStreamsMap(mapObj) {
  cachedStreamsMap = mapObj;
  try {
    const store = getSessionStore();
    await store.set({ [STORAGE_KEY_TAB_STREAMS]: mapObj });
  } catch {
    // Ignore transient storage errors
  }
}

async function loadMetaCache() {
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

async function saveMetaCache(cacheObj) {
  cachedMetaStore = cacheObj;
  try {
    const store = getSessionStore();
    await store.set({ [STORAGE_KEY_META_CACHE]: cacheObj });
  } catch {
    // Ignore transient storage errors
  }
}

async function updateBadge(tabId, videoCount) {
  if (!Number.isInteger(tabId) || tabId < 0) return;
  try {
    await chrome.action.setBadgeBackgroundColor({ tabId, color: "#2563eb" });
    await chrome.action.setBadgeText({ tabId, text: videoCount > 0 ? String(videoCount) : "" });
  } catch {
    // Tab may already be closed
  }
}

function mergeStreams(existingList, newCandidates) {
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

async function isPatreactionTab(tabId, details) {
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

function pageDomMetaCollector() {
  const pickText = (selectors) => {
    for (const sel of selectors) {
      const el = document.querySelector(sel);
      const txt = el?.textContent?.replace(/\s+/g, " ").trim();
      if (txt) return txt;
    }
    return "";
  };

  let ldAuthor = "";
  for (const sc of document.querySelectorAll('script[type="application/ld+json"]')) {
    try {
      const parsed = JSON.parse(sc.textContent || "");
      const arr = Array.isArray(parsed) ? parsed : [parsed];
      for (const obj of arr) {
        const a = obj?.author;
        if (typeof a === "string" && a.trim()) {
          ldAuthor = a.trim();
          break;
        }
        if (a && typeof a === "object" && typeof a.name === "string" && a.name.trim()) {
          ldAuthor = a.name.trim();
          break;
        }
      }
      if (ldAuthor) break;
    } catch {
      // ignore invalid JSON-LD
    }
  }

  const metaTitle =
    document.querySelector('meta[property="og:title"]')?.getAttribute("content")?.trim() || "";
  const heading = pickText([
    "main h1",
    "article h1",
    ".entry-title",
    ".post-title",
    "h1",
    "[data-testid*='title']",
    "h2",
  ]);
  const genericTitles = new Set(["stream link", "patreon video link", "video player", "patreaction"]);
  const chosenHeading = heading && !genericTitles.has(heading.toLowerCase()) ? heading : "";
  const rawTitle = chosenHeading || metaTitle || document.title || heading || "";

  const metaAuthor =
    document.querySelector('meta[name="author"]')?.getAttribute("content")?.trim() || "";
  const rawCreator =
    pickText([
      "a[href*='/creator/']",
      "a[href*='/creators/']",
      "a[href*='/c/']",
      "a[href*='patreon.com/']",
      "[data-testid*='creator']",
      ".creator-name",
      ".streamer-name",
      ".author-name",
      ".post-author",
      "[rel='author']",
      ".breadcrumb a:nth-child(2)",
    ]) ||
    metaAuthor ||
    ldAuthor;

  const linkedHostUrls = [];
  for (const el of document.querySelectorAll("a[href], iframe[src]")) {
    const raw = el.tagName === "IFRAME" ? el.src : el.href;
    if (!raw) continue;
    try {
      const u = new URL(raw, location.href);
      const h = u.hostname.toLowerCase();
      if (h === "host.patreaction.com" || (h.startsWith("host.") && h.endsWith(".patreaction.com"))) {
        linkedHostUrls.push(u.href);
      }
    } catch {
      // ignore
    }
  }

  return { rawTitle, rawCreator, linkedHostUrls };
}

async function extractPostMetadataFromTab(tabId, fallbackUrl = "", fallbackTitle = "") {
  try {
    const results = await chrome.scripting.executeScript({
      target: { tabId },
      func: pageDomMetaCollector,
    });
    const res = results?.[0]?.result;
    if (!res) return null;
    const parsed = parseCreatorAndTitle({
      rawTitle: res.rawTitle || fallbackTitle,
      rawCreator: res.rawCreator || "",
      url: fallbackUrl,
    });
    if (!parsed.creator && !parsed.title) return null;
    return {
      creator: parsed.creator,
      title: parsed.title,
      postUrl: fallbackUrl,
      linkedHostUrls: Array.isArray(res.linkedHostUrls) ? res.linkedHostUrls : [],
      updatedAt: Date.now(),
    };
  } catch {
    return null;
  }
}

async function recordPostMetadata(tabId, meta) {
  if (!meta) return;
  await enqueueStorageTask(async () => {
    const cache = await loadMetaCache();
    const compact = {
      creator: meta.creator || "",
      title: meta.title || "",
      postUrl: meta.postUrl || "",
      updatedAt: meta.updatedAt || Date.now(),
    };
    if (Number.isInteger(tabId)) {
      cache.byTabId[String(tabId)] = compact;
    }
    if (compact.creator || compact.title) {
      cache.latest = compact;
    }
    for (const hUrl of meta.linkedHostUrls || []) {
      cache.byHostUrl[hUrl] = compact;
      cache.byHostUrl[getPageRouteKey(hUrl)] = compact;
    }
    // Trim oldest host URL entries if cache grows large
    const hostKeys = Object.keys(cache.byHostUrl);
    if (hostKeys.length > MAX_HOST_URL_CACHE) {
      hostKeys
        .sort((a, b) => (cache.byHostUrl[a]?.updatedAt || 0) - (cache.byHostUrl[b]?.updatedAt || 0))
        .slice(0, hostKeys.length - MAX_HOST_URL_CACHE)
        .forEach((k) => {
          delete cache.byHostUrl[k];
        });
    }
    await saveMetaCache(cache);
  });
}

async function extractPatreactionPageData(tabId, tabUrl, fallbackTitle) {
  try {
    const results = await chrome.scripting.executeScript({
      target: { tabId, allFrames: true },
      func: () => {
        const isTop = window.top === window;
        let rawTitle = "";
        let rawCreator = "";

        if (isTop) {
          const pickText = (selectors) => {
            for (const sel of selectors) {
              const el = document.querySelector(sel);
              const txt = el?.textContent?.replace(/\s+/g, " ").trim();
              if (txt) return txt;
            }
            return "";
          };
          const metaTitle =
            document.querySelector('meta[property="og:title"]')?.getAttribute("content")?.trim() || "";
          const heading = pickText([
            "main h1",
            "article h1",
            ".entry-title",
            ".post-title",
            "h1",
            "[data-testid*='title']",
            "h2",
          ]);
          const genericTitles = new Set(["stream link", "patreon video link", "video player"]);
          const chosenHeading =
            heading && !genericTitles.has(heading.toLowerCase()) ? heading : "";
          rawTitle = chosenHeading || metaTitle || document.title || heading || "";
          rawCreator = pickText([
            "a[href*='/creator/']",
            "a[href*='/creators/']",
            "a[href*='/c/']",
            "a[href*='patreon.com/']",
            "[data-testid*='creator']",
            ".creator-name",
            ".streamer-name",
            ".author-name",
            ".post-author",
            "[rel='author']",
          ]);
        }

        const discovered = [];
        const addUrl = (url, label = "", isDirectMediaElement = false) => {
          if (!url || typeof url !== "string") return;
          const trimmed = url.trim();
          if (!/^https?:\/\//i.test(trimmed)) return;
          discovered.push({ url: trimmed, label, isDirectMediaElement });
        };

        const streamHintRe = /(?:\.m3u8|\.mp4|mux\.com|vimeo\.com|vimeocdn\.com|streamable\.com|patreonusercontent\.com)/i;
        const qualityLabelRe = /\b(?:auto\s*quality|high|medium|low|2160p|1440p|1080p|720p|480p|360p|source|download|stream)\b/i;

        for (const a of document.querySelectorAll("a[href]")) {
          const href = a.href || "";
          const label = (a.textContent || "").replace(/\s+/g, " ").trim().slice(0, 60);
          if (streamHintRe.test(href) || (qualityLabelRe.test(label) && !href.startsWith(location.origin))) {
            addUrl(href, label, false);
          }
        }

        for (const v of document.querySelectorAll("video")) {
          if (v.currentSrc && !v.currentSrc.startsWith("blob:")) {
            addUrl(v.currentSrc, "", true);
          }
          const srcAttr = v.getAttribute("src");
          if (srcAttr && !srcAttr.startsWith("blob:")) {
            try {
              addUrl(new URL(srcAttr, location.href).href, "", true);
            } catch {
              // ignore
            }
          }
        }
        for (const s of document.querySelectorAll("video source[src], source[src]")) {
          const srcAttr = s.getAttribute("src");
          if (srcAttr && !srcAttr.startsWith("blob:")) {
            try {
              addUrl(new URL(srcAttr, location.href).href, s.getAttribute("label") || "", true);
            } catch {
              // ignore
            }
          }
        }
        for (const f of document.querySelectorAll("iframe[src]")) {
          const fSrc = f.getAttribute("src");
          if (fSrc && fSrc !== "about:blank") {
            try {
              addUrl(new URL(fSrc, location.href).href, "", false);
            } catch {
              // ignore
            }
          }
        }

        try {
          for (const entry of performance.getEntriesByType("resource")) {
            const name = entry?.name || "";
            if (streamHintRe.test(name)) {
              addUrl(name, "", false);
            }
          }
        } catch {
          // ignore
        }

        const scriptUrlRe = /https?:\\?\/\\?\/[^\s"'`<>\\]+(?:\.m3u8|\.mp4)(?:\?[^\s"'`<>\\]*)?/gi;
        for (const sc of document.querySelectorAll("script:not([src])")) {
          const txt = (sc.textContent || "").slice(0, 200000);
          if (!txt || (!txt.includes(".m3u8") && !txt.includes(".mp4"))) continue;
          const matches = txt.match(scriptUrlRe) || [];
          for (const rawM of matches) {
            const unescaped = rawM
              .replace(/\\\//g, "/")
              .replace(/\\u0026/gi, "&")
              .replace(/\\u002f/gi, "/");
            addUrl(unescaped, "", false);
          }
        }

        return { isTop, rawTitle, rawCreator, discovered };
      },
    });

    let rawTitle = "";
    let rawCreator = "";
    const rawItems = [];
    for (const frame of results || []) {
      const res = frame?.result;
      if (!res) continue;
      if (res.isTop) {
        rawTitle = res.rawTitle || "";
        rawCreator = res.rawCreator || "";
      }
      if (Array.isArray(res.discovered)) {
        rawItems.push(...res.discovered);
      }
    }

    const candidates = [];
    for (const item of rawItems) {
      const cand = classifyStreamCandidate(item.url, {
        allowAnyHost: true,
        label: item.label || "",
        isDirectMediaElement: Boolean(item.isDirectMediaElement),
      });
      if (cand) candidates.push(cand);
    }

    const parsed = parseCreatorAndTitle({
      rawTitle: rawTitle || fallbackTitle,
      rawCreator,
      url: tabUrl,
    });

    return {
      creator: parsed.creator,
      title: parsed.title,
      candidates,
    };
  } catch {
    const parsed = parseCreatorAndTitle({ rawTitle: fallbackTitle, rawCreator: "", url: tabUrl });
    return {
      creator: parsed.creator,
      title: parsed.title,
      candidates: [],
    };
  }
}

async function resolveMetadataForTab(tab, localMeta) {
  let creator = localMeta?.creator || "";
  let title = localMeta?.title || "";
  let metaSource = creator || title ? "page" : "";

  const needFallback = isHostPlayerUrl(tab.url) || !creator || !title;
  if (!needFallback) {
    return { creator, title, metaSource };
  }

  const cache = await enqueueStorageTask(() => loadMetaCache());

  // Tier 1: Exact or route-matched host URL in meta cache
  const routeKey = getPageRouteKey(tab.url || "");
  const hostMatch = cache.byHostUrl[tab.url || ""] || cache.byHostUrl[routeKey];
  if (hostMatch && (hostMatch.creator || hostMatch.title)) {
    creator = creator || hostMatch.creator || "";
    title = title || hostMatch.title || "";
    metaSource = "linked_post";
  }

  // Tier 2: Opener tab metadata (cache or live extract)
  if ((!creator || !title) && Number.isInteger(tab.openerTabId)) {
    let openerMeta = cache.byTabId[String(tab.openerTabId)];
    if (!openerMeta) {
      try {
        const openerTab = await chrome.tabs.get(tab.openerTabId);
        if (openerTab?.url && isPatreactionUrl(openerTab.url) && !isHostPlayerUrl(openerTab.url)) {
          openerMeta = await extractPostMetadataFromTab(
            openerTab.id,
            openerTab.url,
            openerTab.title || ""
          );
          if (openerMeta) {
            await recordPostMetadata(openerTab.id, openerMeta);
          }
        }
      } catch {
        // Opener tab closed or inaccessible
      }
    }
    if (openerMeta && (openerMeta.creator || openerMeta.title)) {
      creator = creator || openerMeta.creator || "";
      title = title || openerMeta.title || "";
      metaSource = metaSource || "opener";
    }
  }

  // Tier 3: Scan currently open patreaction.com post tabs for link match or most recent post tab
  if (!creator || !title) {
    try {
      const postTabs = await chrome.tabs.query({
        url: ["*://patreaction.com/*", "*://www.patreaction.com/*"],
      });
      postTabs.sort((a, b) => (b.lastAccessed || 0) - (a.lastAccessed || 0));

      let fallbackPostMeta = null;
      for (const pTab of postTabs.slice(0, 6)) {
        if (!Number.isInteger(pTab.id) || isHostPlayerUrl(pTab.url)) continue;
        const pMeta = await extractPostMetadataFromTab(pTab.id, pTab.url || "", pTab.title || "");
        if (!pMeta) continue;
        await recordPostMetadata(pTab.id, pMeta);

        const linksMatch = (pMeta.linkedHostUrls || []).some(
          (u) => u === tab.url || getPageRouteKey(u) === routeKey
        );
        if (linksMatch) {
          creator = creator || pMeta.creator || "";
          title = title || pMeta.title || "";
          metaSource = "linked_post";
          break;
        }
        if (!fallbackPostMeta && (pMeta.creator || pMeta.title)) {
          fallbackPostMeta = pMeta;
        }
      }

      if ((!creator || !title) && fallbackPostMeta) {
        creator = creator || fallbackPostMeta.creator || "";
        title = title || fallbackPostMeta.title || "";
        metaSource = metaSource || "recent_post";
      }
    } catch {
      // Ignore tab query errors
    }
  }

  // Tier 4: Latest cached patreaction post metadata
  if ((!creator || !title) && cache.latest) {
    creator = creator || cache.latest.creator || "";
    title = title || cache.latest.title || "";
    if (creator || title) metaSource = metaSource || "recent_post";
  }

  return { creator, title, metaSource };
}

async function checkServerHealth(serverUrl) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 2500);
  try {
    const resp = await fetch(`${serverUrl}/api/health`, {
      method: "GET",
      signal: controller.signal,
    });
    const data = await resp.json().catch(() => ({}));
    return {
      online: resp.ok && Boolean(data?.ok),
      status: resp.status,
      app: data?.app || "",
      ffmpegReady: Boolean(data?.ffmpeg_ready),
      error: resp.ok ? "" : data?.error || `HTTP ${resp.status}`,
    };
  } catch (err) {
    return {
      online: false,
      status: 0,
      app: "",
      ffmpegReady: false,
      error: err?.name === "AbortError" ? "응답 시간 초과" : "서버에 연결할 수 없습니다.",
    };
  } finally {
    clearTimeout(timer);
  }
}

async function enqueueToLocalServer(serverUrl, payload) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 5000);
  try {
    const resp = await fetch(`${serverUrl}/api/patreon/downloads/direct`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      signal: controller.signal,
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      return {
        ok: false,
        status: resp.status,
        error: data?.error || `서버 오류 (HTTP ${resp.status})`,
      };
    }
    return { ok: true, status: resp.status, data };
  } catch (err) {
    return {
      ok: false,
      status: 0,
      error: err?.name === "AbortError" ? "서버 요청 시간 초과" : "streamrecorderJS 서버 연결 실패",
    };
  } finally {
    clearTimeout(timer);
  }
}

function sanitizeDownloadFilename(raw) {
  const cleaned = String(raw || "")
    .replace(/[\\/:*?"<>|]/g, "_")
    .replace(/\s+/g, " ")
    .replace(/^\.+|\.+$/g, "")
    .trim();
  return (cleaned || "patreaction_video").slice(0, 100) + ".mp4";
}

if (typeof chrome !== "undefined" && chrome.webRequest && chrome.tabs && chrome.runtime) {
  chrome.webRequest.onBeforeRequest.addListener(
    (details) => {
      if (!Number.isInteger(details.tabId) || details.tabId < 0) return;
      const candidate = classifyStreamCandidate(details.url);
      if (!candidate) return;

      enqueueStorageTask(async () => {
        const allowed = await isPatreactionTab(details.tabId, details);
        if (!allowed) return;

        const mapObj = await loadTabStreamsMap();
        const tabKey = String(details.tabId);
        mapObj[tabKey] = mergeStreams(mapObj[tabKey], [candidate]);

        await saveTabStreamsMap(mapObj);
        const groups = groupStreamsByVideo(mapObj[tabKey]);
        await updateBadge(details.tabId, groups.length);
      });
    },
    {
      urls: [
        "*://*.mux.com/*",
        "*://*.vimeo.com/*",
        "*://*.vimeocdn.com/*",
        "*://*.streamable.com/*",
        "*://*.patreonusercontent.com/*",
      ],
    }
  );

  chrome.tabs.onUpdated.addListener((tabId, changeInfo, tab) => {
    const newUrl = changeInfo.url || tab?.url;
    if (!newUrl) return;
    const prevUrl = tabUrlCache.get(tabId);
    tabUrlCache.set(tabId, newUrl);

    const routeChanged = prevUrl && getPageRouteKey(prevUrl) !== getPageRouteKey(newUrl);
    const leftPatreaction = !isPatreactionUrl(newUrl);

    if (routeChanged || (changeInfo.url && leftPatreaction)) {
      enqueueStorageTask(async () => {
        const mapObj = await loadTabStreamsMap();
        const tabKey = String(tabId);
        if (mapObj[tabKey]) {
          delete mapObj[tabKey];
          await saveTabStreamsMap(mapObj);
        }
        await updateBadge(tabId, 0);
      });
    }

    if (changeInfo.status === "complete" && isPatreactionUrl(newUrl) && !isHostPlayerUrl(newUrl)) {
      void (async () => {
        const meta = await extractPostMetadataFromTab(tabId, newUrl, tab?.title || "");
        if (meta) {
          await recordPostMetadata(tabId, meta);
        }
      })();
    }
  });

  chrome.tabs.onRemoved.addListener((tabId) => {
    tabUrlCache.delete(tabId);
    enqueueStorageTask(async () => {
      const mapObj = await loadTabStreamsMap();
      const tabKey = String(tabId);
      if (mapObj[tabKey]) {
        delete mapObj[tabKey];
        await saveTabStreamsMap(mapObj);
      }
      const cache = await loadMetaCache();
      if (cache.byTabId[tabKey]) {
        delete cache.byTabId[tabKey];
        await saveMetaCache(cache);
      }
    });
  });

  chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
    const type = message?.type;

    if (type === "GET_TAB_STATE") {
      (async () => {
        const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
        const serverUrl = await getSavedServerUrl();
        if (!tab || !Number.isInteger(tab.id)) {
          sendResponse({
            tabId: null,
            tabUrl: "",
            isPatreaction: false,
            pageTitle: "",
            pageCreator: "",
            metaSource: "",
            streams: [],
            videoGroups: [],
            serverUrl,
          });
          return;
        }

        const tabUrl = tab.url || "";
        tabUrlCache.set(tab.id, tabUrl);
        const onPatreaction = isPatreactionUrl(tabUrl);

        let localData = { creator: "", title: "", candidates: [] };
        let resolvedMeta = { creator: "", title: "", metaSource: "" };
        if (onPatreaction) {
          localData = await extractPatreactionPageData(tab.id, tabUrl, tab.title || "");
          resolvedMeta = await resolveMetadataForTab(tab, localData);
        }

        const streams = await enqueueStorageTask(async () => {
          const mapObj = await loadTabStreamsMap();
          const tabKey = String(tab.id);
          if (localData.candidates.length > 0) {
            mapObj[tabKey] = mergeStreams(mapObj[tabKey], localData.candidates);
            await saveTabStreamsMap(mapObj);
          }
          return Array.isArray(mapObj[tabKey]) ? mapObj[tabKey] : [];
        });

        const videoGroups = groupStreamsByVideo(streams);
        await updateBadge(tab.id, videoGroups.length);

        const formattedTitle = formatAutoFilenameTitle(resolvedMeta.creator, resolvedMeta.title);
        sendResponse({
          tabId: tab.id,
          tabUrl,
          isPatreaction: onPatreaction,
          pageCreator: resolvedMeta.creator,
          pageTitle: formattedTitle,
          metaSource: resolvedMeta.metaSource,
          streams,
          videoGroups,
          serverUrl,
        });
      })();
      return true;
    }

    if (type === "CHECK_SERVER") {
      (async () => {
        const serverUrl = message.serverUrl
          ? normalizeServerUrl(message.serverUrl)
          : await getSavedServerUrl();
        const health = await checkServerHealth(serverUrl);
        sendResponse({ ...health, serverUrl });
      })().catch((err) => {
        sendResponse({ online: false, status: 0, error: String(err?.message || err) });
      });
      return true;
    }

    if (type === "SAVE_SERVER_URL") {
      (async () => {
        const clean = normalizeServerUrl(message.serverUrl);
        await chrome.storage.local.set({ [STORAGE_KEY_SERVER_URL]: clean });
        const health = await checkServerHealth(clean);
        sendResponse({ ok: true, serverUrl: clean, health });
      })().catch((err) => {
        sendResponse({ ok: false, error: String(err?.message || err) });
      });
      return true;
    }

    if (type === "ENQUEUE_SERVER") {
      (async () => {
        const serverUrl = await getSavedServerUrl();
        const result = await enqueueToLocalServer(serverUrl, {
          url: message.url || "",
          referer: message.referer || DEFAULT_REFERER,
          title: message.title || "",
          creator_name: message.creatorName || "",
          page_url: message.pageUrl || "",
        });
        sendResponse(result);
      })();
      return true;
    }

    if (type === "DIRECT_DOWNLOAD") {
      (async () => {
        try {
          const filename = sanitizeDownloadFilename(message.title);
          const downloadId = await chrome.downloads.download({
            url: message.url,
            filename,
            conflictAction: "uniquify",
          });
          sendResponse({ ok: true, downloadId, filename });
        } catch (err) {
          sendResponse({ ok: false, error: String(err?.message || err) });
        }
      })();
      return true;
    }

    if (type === "CLEAR_TAB_STREAMS") {
      (async () => {
        const tabId = message.tabId;
        if (!Number.isInteger(tabId)) {
          sendResponse({ ok: false });
          return;
        }
        await enqueueStorageTask(async () => {
          const mapObj = await loadTabStreamsMap();
          delete mapObj[String(tabId)];
          await saveTabStreamsMap(mapObj);
          await updateBadge(tabId, 0);
        });
        sendResponse({ ok: true });
      })();
      return true;
    }

    return false;
  });
}
