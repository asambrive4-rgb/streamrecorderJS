import { useCallback, useEffect, useState } from "react";

export type ThemeMode = "Dark" | "Light" | "System";
export type ResolvedTheme = "dark" | "light";

function getSystemTheme(): ResolvedTheme {
  if (typeof window !== "undefined" && window.matchMedia) {
    return window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
  }
  return "dark";
}

export function resolveThemeMode(mode: string | undefined | null, sys: ResolvedTheme = getSystemTheme()): ResolvedTheme {
  if (mode === "Light") return "light";
  if (mode === "System") return sys;
  return "dark";
}

export function syncThemeDomAndStorage(mode: ThemeMode, resolved: ResolvedTheme): void {
  if (typeof document !== "undefined") {
    document.documentElement.setAttribute("data-theme", resolved);
  }
  try {
    localStorage.setItem("srjs_theme_mode", mode);
    localStorage.setItem("srjs_theme", resolved);
  } catch {
    // Ignore storage quota errors
  }
}

export function useTheme(initialMode: ThemeMode = "Dark") {
  const [mode, setMode] = useState<ThemeMode>(() => {
    try {
      const saved = localStorage.getItem("srjs_theme_mode");
      if (saved === "Dark" || saved === "Light" || saved === "System") return saved;
    } catch {
      // ignore
    }
    return initialMode;
  });

  const [systemTheme, setSystemTheme] = useState<ResolvedTheme>(getSystemTheme);
  const resolved = resolveThemeMode(mode, systemTheme);

  const updateMode = useCallback((next: ThemeMode) => {
    setMode(next);
    syncThemeDomAndStorage(next, resolveThemeMode(next, getSystemTheme()));
  }, []);

  useEffect(() => {
    syncThemeDomAndStorage(mode, resolved);
    if (mode !== "System" || typeof window === "undefined" || !window.matchMedia) return;
    const mq = window.matchMedia("(prefers-color-scheme: light)");
    const onChange = () => {
      const nextSys: ResolvedTheme = mq.matches ? "light" : "dark";
      setSystemTheme(nextSys);
      syncThemeDomAndStorage("System", nextSys);
    };
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, [mode, resolved]);

  return { mode, resolved, updateMode };
}
