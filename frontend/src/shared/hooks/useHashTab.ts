import { useCallback, useEffect, useMemo, useRef, useState } from "react";

export function readTabFromHash<T extends string>(
  validTabs: readonly T[],
  defaultTab: T,
  hashOverride?: string | null,
): T {
  const validSet = new Set<string>(validTabs);
  const rawHash =
    hashOverride !== undefined && hashOverride !== null
      ? String(hashOverride)
      : typeof window !== "undefined"
        ? window.location.hash
        : "";

  let key = rawHash.replace(/^#/, "").trim();
  if (!key) return defaultTab;

  try {
    key = decodeURIComponent(key);
  } catch {
    // Keep raw key on malformed percent encoding
  }

  if (key.startsWith("tab-")) {
    key = key.slice(4);
  }

  return validSet.has(key) ? (key as T) : defaultTab;
}

export function buildTabHash(tabName: string): string {
  const clean = String(tabName || "").trim();
  return clean ? `#${clean}` : "";
}

export interface UseHashTabOptions<T extends string> {
  validTabs: readonly T[];
  defaultTab: T;
  replaceInitialHash?: boolean;
  canHandlePopstate?: (event: PopStateEvent | HashChangeEvent) => boolean;
}

export function useHashTab<T extends string>({
  validTabs,
  defaultTab,
  replaceInitialHash = true,
  canHandlePopstate,
}: UseHashTabOptions<T>) {
  const validKey = validTabs.join("|");
  const stableValidTabs = useMemo(() => validTabs, [validKey]); // eslint-disable-line react-hooks/exhaustive-deps

  const [activeTab, setActiveTabState] = useState<T>(() =>
    readTabFromHash(stableValidTabs, defaultTab),
  );
  const canHandleRef = useRef(canHandlePopstate);
  useEffect(() => {
    canHandleRef.current = canHandlePopstate;
  }, [canHandlePopstate]);

  useEffect(() => {
    if (!replaceInitialHash || typeof window === "undefined") return;
    const initial = readTabFromHash(stableValidTabs, defaultTab);
    const targetHash = buildTabHash(initial);
    if (
      targetHash &&
      window.location.hash !== targetHash &&
      !(window.history.state && window.history.state.mediaPlayerOpen)
    ) {
      window.history.replaceState({ tab: initial }, "", targetHash);
    }
  }, [stableValidTabs, defaultTab, replaceInitialHash]);

  useEffect(() => {
    const onNav = (e: PopStateEvent | HashChangeEvent) => {
      if ("state" in e && e.state && (e.state as { mediaPlayerOpen?: boolean }).mediaPlayerOpen) {
        return;
      }
      if (canHandleRef.current && !canHandleRef.current(e)) {
        return;
      }
      const next = readTabFromHash(stableValidTabs, defaultTab);
      setActiveTabState(next);
    };
    window.addEventListener("hashchange", onNav);
    window.addEventListener("popstate", onNav);
    return () => {
      window.removeEventListener("hashchange", onNav);
      window.removeEventListener("popstate", onNav);
    };
  }, [stableValidTabs, defaultTab]);

  const setTab = useCallback(
    (tabName: T, { replace = false, updateHash = true }: { replace?: boolean; updateHash?: boolean } = {}) => {
      const next = stableValidTabs.includes(tabName) ? tabName : defaultTab;
      if (updateHash && typeof window !== "undefined") {
        const nextHash = buildTabHash(next);
        if (nextHash && window.location.hash !== nextHash) {
          const st = { tab: next };
          if (replace) {
            window.history.replaceState(st, "", nextHash);
          } else {
            window.history.pushState(st, "", nextHash);
          }
        }
      }
      setActiveTabState(next);
      return next;
    },
    [stableValidTabs, defaultTab],
  );

  return { activeTab, setTab };
}
