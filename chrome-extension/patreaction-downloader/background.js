// 역할: 크롬 확장 서비스 워커 이벤트 리스너 등록 및 스트림 감지·메시지 오케스트레이션 모듈

import {
  DEFAULT_REFERER,
  classifyStreamCandidate,
  formatAutoFilenameTitle,
  groupStreamsByVideo,
} from "./stream_utils.js";
import {
  STORAGE_KEY_SERVER_URL,
  enqueueStorageTask,
  getPageRouteKey,
  getSavedServerUrl,
  isHostPlayerUrl,
  isPatreactionTab,
  isPatreactionUrl,
  loadMetaCache,
  loadTabStreamsMap,
  mergeStreams,
  normalizeServerUrl,
  sanitizeDownloadFilename,
  saveMetaCache,
  saveTabStreamsMap,
  tabUrlCache,
  updateBadge,
} from "./storage.js";
import {
  extractPatreactionPageData,
  extractPostMetadataFromTab,
  recordPostMetadata,
  resolveMetadataForTab,
} from "./meta_extractor.js";
import { checkServerHealth, enqueueToLocalServer } from "./server_bridge.js";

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
