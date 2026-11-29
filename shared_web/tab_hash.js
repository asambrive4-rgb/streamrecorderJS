/* ==========================================================================
   Shared URL Hash Tab Persistence & History Helper
   ========================================================================== */

/**
 * Parse the active tab name from a URL hash string (defaults to window.location.hash).
 * Tolerates both `#<tab>` and `#tab-<tab>` formats.
 *
 * @param {string[] | Set<string>} validTabs
 * @param {string} defaultTab
 * @param {string | null} [hashOverride]
 * @returns {string}
 */
export function readTabFromHash(validTabs, defaultTab, hashOverride = null) {
  const validSet = validTabs instanceof Set ? validTabs : new Set(validTabs || []);
  const rawHash =
    hashOverride !== null && hashOverride !== undefined
      ? String(hashOverride)
      : typeof window !== "undefined"
      ? window.location.hash
      : "";

  let key = rawHash.replace(/^#/, "").trim();
  if (!key) return defaultTab;

  try {
    key = decodeURIComponent(key);
  } catch {
    // Keep raw key if malformed percent-encoding
  }

  if (key.startsWith("tab-")) {
    key = key.slice(4);
  }

  return validSet.has(key) ? key : defaultTab;
}

/**
 * Build a canonical URL hash for a tab name.
 *
 * @param {string} tabName
 * @returns {string}
 */
export function buildTabHash(tabName) {
  const name = String(tabName || "").trim();
  return name ? `#${name}` : "";
}

/**
 * Manage tab state synchronized with URL hash & browser Back/Forward navigation.
 * Designed to coexist peacefully with sub-view history entries (e.g. media player overlay).
 *
 * @param {object} opts
 * @param {string[] | Set<string>} opts.validTabs
 * @param {string} opts.defaultTab
 * @param {(tabName: string, meta?: { changed: boolean, initial?: boolean, fromPopstate?: boolean }) => void} opts.onActivate
 * @param {(event: Event | null) => boolean} [opts.canHandlePopstate]
 */
export function createHashTabManager({ validTabs, defaultTab, onActivate, canHandlePopstate }) {
  const validSet = validTabs instanceof Set ? validTabs : new Set(validTabs || []);
  let currentTab = readTabFromHash(validSet, defaultTab);
  let listening = false;

  const normalize = (tabName) => (validSet.has(tabName) ? tabName : defaultTab);

  const activate = (
    tabName,
    { updateHash = true, replace = false, notify = true, force = false, fromPopstate = false, initial = false } = {}
  ) => {
    const next = normalize(tabName);
    if (updateHash && typeof window !== "undefined") {
      const nextHash = buildTabHash(next);
      if (nextHash && window.location.hash !== nextHash) {
        const nextState = { tab: next };
        if (replace) {
          window.history.replaceState(nextState, "", nextHash);
        } else {
          window.history.pushState(nextState, "", nextHash);
        }
      }
    }

    const changed = next !== currentTab;
    currentTab = next;
    if (notify && (changed || force)) {
      onActivate?.(next, { changed, initial, fromPopstate });
    }
    return next;
  };

  const handleNavigationEvent = (event = null) => {
    if (event && event.state && event.state.mediaPlayerOpen) return;
    if (typeof canHandlePopstate === "function" && !canHandlePopstate(event)) return;
    const next = readTabFromHash(validSet, defaultTab);
    activate(next, { updateHash: false, notify: true, force: false, fromPopstate: true });
  };

  const onHashChange = (e) => handleNavigationEvent(e);
  const onPopstate = (e) => handleNavigationEvent(e);

  const init = ({ replaceInitialHash = false } = {}) => {
    const initialTab = readTabFromHash(validSet, defaultTab);
    currentTab = initialTab;

    if (replaceInitialHash && typeof window !== "undefined") {
      const targetHash = buildTabHash(initialTab);
      if (targetHash && window.location.hash !== targetHash && !(window.history.state && window.history.state.mediaPlayerOpen)) {
        window.history.replaceState({ tab: initialTab }, "", targetHash);
      }
    }

    onActivate?.(initialTab, { changed: true, initial: true, fromPopstate: false });

    if (!listening && typeof window !== "undefined") {
      window.addEventListener("hashchange", onHashChange);
      window.addEventListener("popstate", onPopstate);
      listening = true;
    }
    return initialTab;
  };

  const destroy = () => {
    if (listening && typeof window !== "undefined") {
      window.removeEventListener("hashchange", onHashChange);
      window.removeEventListener("popstate", onPopstate);
      listening = false;
    }
  };

  return {
    init,
    destroy,
    setTab: (tabName, opts) => activate(tabName, opts),
    getCurrentTab: () => currentTab,
    readFromHash: (hashOverride = null) => readTabFromHash(validSet, defaultTab, hashOverride),
  };
}
