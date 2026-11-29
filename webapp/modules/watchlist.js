/* ==========================================================================
   TAB 3.5: Watchlist (볼 영상 목록) — Shared Watchlist Component Adapter
   ========================================================================== */

import {
  createWatchlistController,
  quickAddToWatchlist as sharedQuickAdd,
} from "/shared/watchlist_component.js";
import { state, $, showToast, copyText, api, renderGlobalStatus } from "./core.js";

let controller = null;

/**
 * Shared helper called by Library, VOD, and Patreon tabs to add items directly.
 */
export async function quickAddToWatchlist(payload) {
  return sharedQuickAdd(payload, { apiFetch: api, showToast });
}

export function bindWatchlistEvents() {
  const mountEl = $("#watchlistMount");
  if (!mountEl) return;
  if (controller) controller.destroy();

  const toastStackEl = $("#toastStack");
  toastStackEl?.classList.add("wl-scope");

  controller = createWatchlistController({
    mountEl,
    modalMountEl: document.body,
    toastStackEl,
    api,
    showToast,
    copyText,
    getExtraStreamers: () => (state.streamers || []).map((s) => s.name || s.id).filter(Boolean),
    isActive: () => state.activeTab === "watchlist",
    isBlocked: () => {
      const sm = $("#streamerModalBackdrop");
      return Boolean(sm && !sm.classList.contains("hidden"));
    },
    onOpenLocal: async (item) => {
      try {
        await api("/api/watchlist/open-local", {
          method: "POST",
          body: JSON.stringify({ path: item.url }),
        });
      } catch (err) {
        showToast(err.message, "err");
      }
    },
    onCountChange: () => renderGlobalStatus(),
    initialData: state.watchlist,
    waitForInitialData: true,
    cacheKey: "srjs_wl_cache_v1",
  });
}

export function renderWatchlist() {
  controller?.setData(state.watchlist);
  renderGlobalStatus();
}

export function closeWatchlistModals() {
  controller?.closeModals();
}
