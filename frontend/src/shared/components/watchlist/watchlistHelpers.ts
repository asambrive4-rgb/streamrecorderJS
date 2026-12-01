import { apiRequest } from "@/shared/api/client";

export type WatchlistPlatform = "youtube" | "patreon" | "streamrecorderJS" | "other";
export type WatchlistSort = "manual" | "newest" | "oldest" | "title";
export type WatchlistViewMode = "list" | "grid";

export interface WatchlistItem {
  id: string;
  url: string;
  title: string;
  platform: WatchlistPlatform | string;
  channel: string;
  folderId: string;
  memo: string;
  thumbnail: string;
  isLocal: boolean;
  isPlaylist: boolean;
  order: number;
  createdAt: number;
}

export interface WatchlistFolder {
  id: string;
  name: string;
  color: string;
}

export interface WatchlistSettings {
  view: WatchlistViewMode | string;
  sort: WatchlistSort | string;
  auto_add_on_paste: boolean;
}

export interface WatchlistState {
  items: WatchlistItem[];
  folders: WatchlistFolder[];
  streamers: string[];
  settings: WatchlistSettings;
}

export const WATCHLIST_CACHE_KEY = "srjs_wl_cache_v1";

export const PLATFORM_META: Record<string, { label: string; badgeClass: string }> = {
  youtube: { label: "YouTube", badgeClass: "bg-[rgba(229,72,77,0.14)] text-[#f27c7f]" },
  patreon: { label: "Patreon", badgeClass: "bg-[rgba(229,152,56,0.15)] text-[#f0b465]" },
  streamrecorderJS: { label: "녹화", badgeClass: "bg-[var(--accent-tint)] text-[var(--accent-text)]" },
  other: { label: "기타", badgeClass: "bg-[var(--bg-inset)] text-[var(--text-secondary)]" },
};

export const FOLDER_COLORS = [
  "#6B8EF2",
  "#30A46C",
  "#E5484D",
  "#E59838",
  "#8B5CF6",
  "#EC4899",
  "#14B8A6",
  "#06B6D4",
  "#F97316",
  "#64748B",
];

const AVATAR_COLORS = ["#6B8EF2", "#30A46C", "#E59838", "#8B5CF6", "#EC4899", "#14B8A6", "#F97316"];

export function hashChannelColor(name: string): string {
  let h = 0;
  for (let i = 0; i < name.length; i += 1) {
    h = (h * 31 + name.charCodeAt(i)) | 0;
  }
  return AVATAR_COLORS[Math.abs(h) % AVATAR_COLORS.length];
}

export function formatWlDate(ts: number | string | undefined): string {
  const d = new Date(Number(ts) || Date.now());
  if (Number.isNaN(d.getTime())) return "";
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

export function normalizeWatchlistState(data: unknown): WatchlistState {
  const src = data && typeof data === "object" ? (data as Record<string, any>) : {};
  const settings = src.settings && typeof src.settings === "object" ? src.settings : {};
  return {
    items: Array.isArray(src.items) ? src.items : [],
    folders: Array.isArray(src.folders) ? src.folders : [],
    streamers: Array.isArray(src.streamers) ? src.streamers : [],
    settings: {
      view: settings.view === "grid" ? "grid" : "list",
      sort:
        settings.sort === "newest" || settings.sort === "oldest" || settings.sort === "title"
          ? settings.sort
          : "manual",
      auto_add_on_paste: settings.auto_add_on_paste !== false,
    },
  };
}

export function isLocalPath(str: string): boolean {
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

export function isLikelyWatchlistInput(str: string): boolean {
  const s = String(str || "").trim();
  if (!s || /\s/.test(s)) return isLocalPath(s);
  return (
    /^https?:\/\/\S+$/i.test(s) ||
    isLocalPath(s) ||
    /^[a-z0-9.-]+\.[a-z]{2,}(?:[/?#]|$)/i.test(s)
  );
}

export function extractYouTubeId(url: string): string | null {
  try {
    const u = new URL(url);
    const host = u.hostname.replace(/^www\./, "").replace(/^m\./, "");
    if (host === "youtu.be") return u.pathname.slice(1).split("/")[0] || null;
    if (host.includes("youtube.com")) {
      const v = u.searchParams.get("v");
      if (v) return v;
      const m = u.pathname.match(/^\/(shorts|live|embed|v)\/([^/?#]+)/);
      if (m) return m[2];
    }
  } catch {
    // Invalid URL
  }
  return null;
}

export function previewParseInput(rawInput: string): {
  platform: WatchlistPlatform;
  channel: string;
  thumbnail: string;
  isPlaylist: boolean;
} {
  const raw = String(rawInput || "").trim();
  const res = { platform: "other" as WatchlistPlatform, channel: "", thumbnail: "", isPlaylist: false };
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
    // ignore
  }
  return res;
}

export function resizeImageFileToDataUrl(file: File, maxW = 480): Promise<string> {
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
        const ctx = canvas.getContext("2d");
        if (!ctx) {
          reject(new Error("Canvas unavailable"));
          return;
        }
        ctx.drawImage(img, 0, 0, w, h);
        resolve(canvas.toDataURL("image/jpeg", 0.82));
      };
      img.onerror = reject;
      img.src = String(reader.result || "");
    };
    reader.onerror = reject;
    reader.readAsDataURL(file);
  });
}

export async function quickAddToWatchlist(
  params: {
    url: string;
    title?: string;
    channel?: string;
    platform?: string;
    memo?: string;
    thumbnail?: string;
  },
  showToast: (msg: string, type?: "ok" | "warn" | "err") => void,
): Promise<WatchlistItem | null> {
  if (!params.url) return null;
  try {
    const res = await apiRequest<{ item?: WatchlistItem }>("/api/watchlist/items", {
      method: "POST",
      body: {
        url: params.url,
        title: params.title ?? "",
        channel: params.channel ?? "",
        platform: params.platform ?? "auto",
        memo: params.memo ?? "",
        thumbnail: params.thumbnail ?? "",
      },
    });
    showToast(`볼 영상에 추가됨: ${(params.title || params.url).slice(0, 36)}`, "ok");
    return res.item ?? null;
  } catch (err: any) {
    showToast(err?.message || "볼 영상 추가 실패", "err");
    return null;
  }
}
