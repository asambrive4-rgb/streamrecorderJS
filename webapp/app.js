/* ==========================================================================
   streamrecorderJS Unified WebApp — ES Module Entrypoint
   Optimized for 960px Half-Screen Desktop + Server Status/Address Popover
   ========================================================================== */

import { createHashTabManager } from "/shared/tab_hash.js";
import { state, $, $$, bindCoreEvents, initThemeListener } from "./modules/core.js";
import { bindLiveEvents, closeStreamerModal } from "./modules/live.js";
import { bindVodEvents } from "./modules/vod.js";
import { bindPatreonEvents } from "./modules/patreon.js";
import { bindLibraryEvents, fetchLibrary } from "./modules/library.js";
import { bindWatchlistEvents, closeWatchlistModals } from "./modules/watchlist.js";
import { bindSettingsEvents, triggerSafeShutdown, triggerSafeRestart } from "./modules/settings.js";
import { connectSSE, stopSSE } from "./modules/sse.js";

const VALID_TABS = ["live", "vod", "patreon", "library", "watchlist", "settings"];

function applyActiveTab(tabName) {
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

const tabManager = createHashTabManager({
  validTabs: VALID_TABS,
  defaultTab: "live",
  onActivate: (tabName) => applyActiveTab(tabName),
});

function switchTab(tabName) {
  if (tabName === state.activeTab && !window.location.hash) return;
  tabManager.setTab(tabName, { updateHash: true });
}

function bindGlobalShortcuts() {
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    const modal = $("#streamerModalBackdrop");
    if (modal && !modal.classList.contains("hidden")) {
      closeStreamerModal();
    }
    const pop = $("#serverPopover");
    if (pop && !pop.classList.contains("hidden")) {
      pop.classList.add("hidden");
    }
    closeWatchlistModals();
  });
}

initThemeListener();
bindCoreEvents({
  onSwitchTab: switchTab,
  onSafeShutdown: () => triggerSafeShutdown({ onShutdownConfirmed: stopSSE }),
  onSafeRestart: () => triggerSafeRestart({ onRestartConfirmed: stopSSE }),
});
bindLiveEvents({ onJumpSettings: () => switchTab("settings") });
bindVodEvents();
bindPatreonEvents();
bindLibraryEvents();
bindWatchlistEvents();
bindSettingsEvents();
bindGlobalShortcuts();
tabManager.init({ replaceInitialHash: false });
document.documentElement.setAttribute("data-tab-ready", "1");
connectSSE();
