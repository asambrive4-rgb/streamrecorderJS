// 역할: Patreaction 페이지 DOM 메타데이터·스트림 후보 추출 및 다단계 탭 메타 보완 모듈

import { classifyStreamCandidate, parseCreatorAndTitle } from "./stream_utils.js";
import {
  MAX_HOST_URL_CACHE,
  enqueueStorageTask,
  getPageRouteKey,
  isHostPlayerUrl,
  isPatreactionUrl,
  loadMetaCache,
  saveMetaCache,
} from "./storage.js";

// IMPORTANT: chrome.scripting.executeScript({ func }) serializes this function via .toString().
// It MUST remain completely self-contained with zero external references or module variables.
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

export async function extractPostMetadataFromTab(tabId, fallbackUrl = "", fallbackTitle = "") {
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

export async function recordPostMetadata(tabId, meta) {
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

export async function extractPatreactionPageData(tabId, tabUrl, fallbackTitle) {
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

export async function resolveMetadataForTab(tab, localMeta) {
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
