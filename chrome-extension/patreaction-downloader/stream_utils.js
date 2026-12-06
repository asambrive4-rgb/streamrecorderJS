export const DEFAULT_REFERER = "https://www.patreon.com/";

const IGNORED_EXT_RE = /\.(?:ts|m4s|m4v|m4a|aac|mp3|vtt|srt|webvtt|jpg|jpeg|png|webp|gif|svg|ico|css|js|mjs|woff2?|ttf)(?:$|\?)/i;
const IGNORED_PATH_RE = /\/(?:storyboard|thumbnail|thumbnails|sprite|sprites|beacon|analytics|metrics|telemetry|ping|texttrack|oembed)(?:\/|$|\?)/i;

function isPatreactionHost(host) {
  return host === "patreaction.com" || host.endsWith(".patreaction.com");
}

function deriveHostType(host) {
  if (host === "mux.com" || host.endsWith(".mux.com")) return "Mux";
  if (
    host === "vimeo.com" ||
    host.endsWith(".vimeo.com") ||
    host === "vimeocdn.com" ||
    host.endsWith(".vimeocdn.com")
  ) {
    return "Vimeo";
  }
  if (host === "streamable.com" || host.endsWith(".streamable.com")) return "Streamable";
  if (host.includes("patreonusercontent.com") || host.includes("patreon.com")) return "Patreon";
  const parts = host.split(".").filter(Boolean);
  if (parts.length >= 2) {
    const base = parts[parts.length - 2];
    return base.charAt(0).toUpperCase() + base.slice(1);
  }
  return host || "CDN";
}

function buildDedupKey(prefix, host, path, label) {
  const cleanLabel = String(label || "").trim().toLowerCase();
  return cleanLabel ? `${prefix}:${host}${path}::${cleanLabel}` : `${prefix}:${host}${path}`;
}

function extractMuxMediaId(host, path) {
  const segs = path.split("/").filter(Boolean);
  if (!segs.length) return "";
  if (host === "stream.mux.com" || host.startsWith("stream.")) {
    const first = segs[0].replace(/\.(?:m3u8|mp4)$/i, "");
    if (first && !/^(?:video|audio|subtitles|rendition|master|hls)$/i.test(first)) {
      return `mux:${first}`;
    }
  }
  return "";
}

export function classifyStreamCandidate(rawUrl, options = {}) {
  const { allowAnyHost = false, label = "", isDirectMediaElement = false } = options;
  let parsed;
  try {
    parsed = new URL(rawUrl);
  } catch {
    return null;
  }
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return null;

  const host = parsed.hostname.toLowerCase();
  const path = parsed.pathname;
  const lowerPath = path.toLowerCase();
  const lowerHref = parsed.href.toLowerCase();
  const cleanLabel = String(label || "").replace(/\s+/g, " ").trim().slice(0, 60);
  const autoBoost = /\bauto\b/i.test(cleanLabel) ? 5 : 0;

  if (IGNORED_EXT_RE.test(lowerPath) || IGNORED_PATH_RE.test(lowerHref)) {
    return null;
  }

  const hasM3u8 =
    lowerPath.endsWith(".m3u8") ||
    /[?&=][^#]*\.m3u8(?:[&#]|$)/i.test(lowerHref) ||
    /[?&]format=m3u8(?:&|$)/i.test(lowerHref);
  const hasMp4 =
    lowerPath.endsWith(".mp4") ||
    /[?&=][^#]*\.mp4(?:[&#]|$)/i.test(lowerHref) ||
    /[?&]format=mp4(?:&|$)/i.test(lowerHref);

  // 1. Mux
  if (host === "mux.com" || host.endsWith(".mux.com")) {
    const mediaId = extractMuxMediaId(host, path);
    if (hasM3u8) {
      if (/\/(?:audio|subtitles)\//i.test(lowerPath)) {
        return null;
      }
      const isRendition =
        /\/rendition\.m3u8$/i.test(lowerPath) ||
        /\/video\//i.test(lowerPath) ||
        lowerPath.includes("chunklist");
      return {
        key: buildDedupKey("mux:hls", host, path, cleanLabel),
        mediaId,
        hostType: "Mux",
        format: "HLS",
        isDirectDownloadable: false,
        isRendition,
        priority: (isRendition ? 70 : 100) + autoBoost,
        url: rawUrl,
        referer: DEFAULT_REFERER,
        label: cleanLabel,
      };
    }
    if (hasMp4) {
      return {
        key: buildDedupKey("mux:mp4", host, path, cleanLabel),
        mediaId,
        hostType: "Mux",
        format: "MP4",
        isDirectDownloadable: true,
        isRendition: false,
        priority: 90 + autoBoost,
        url: rawUrl,
        referer: DEFAULT_REFERER,
        label: cleanLabel,
      };
    }
    return null;
  }

  // 2. Vimeo / Vimeocdn
  if (
    host === "vimeo.com" ||
    host.endsWith(".vimeo.com") ||
    host === "vimeocdn.com" ||
    host.endsWith(".vimeocdn.com")
  ) {
    if (host.includes("fresnel.") || /\/(?:api|oauth|log|stats)\//i.test(lowerPath)) {
      return null;
    }
    if (hasM3u8) {
      if (
        /\/(?:audio|video|subtitles?)\.m3u8$/i.test(lowerPath) ||
        /\/parcel\/(?:audio|video)\//i.test(lowerPath)
      ) {
        return null;
      }
      const isMaster = /\/(?:playlist|master)\.m3u8$/i.test(lowerPath);
      return {
        key: buildDedupKey("vimeo:hls", host, path, cleanLabel),
        mediaId: "",
        hostType: "Vimeo",
        format: "HLS",
        isDirectDownloadable: false,
        isRendition: false,
        priority: (isMaster ? 100 : 80) + autoBoost,
        url: rawUrl,
        referer: DEFAULT_REFERER,
        label: cleanLabel,
      };
    }
    if (hasMp4) {
      if (parsed.searchParams.has("range") || /\/parcel\//i.test(lowerPath)) {
        return null;
      }
      return {
        key: buildDedupKey("vimeo:mp4", host, path, cleanLabel),
        mediaId: "",
        hostType: "Vimeo",
        format: "MP4",
        isDirectDownloadable: true,
        isRendition: false,
        priority: 92 + autoBoost,
        url: rawUrl,
        referer: DEFAULT_REFERER,
        label: cleanLabel,
      };
    }
    const embedMatch = path.match(/^\/video\/(\d+)(?:\/|$)/);
    if (host === "player.vimeo.com" && embedMatch) {
      const vid = embedMatch[1];
      return {
        key: `vimeo:embed:${vid}`,
        mediaId: `vimeo:${vid}`,
        hostType: "Vimeo",
        format: "Embed",
        isDirectDownloadable: false,
        isRendition: false,
        priority: 50 + autoBoost,
        url: rawUrl,
        referer: DEFAULT_REFERER,
        label: cleanLabel,
      };
    }
    return null;
  }

  // 3. Streamable
  if (host === "streamable.com" || host.endsWith(".streamable.com")) {
    const mp4IdMatch = path.match(/\/video\/mp4\/([a-z0-9]+)(?:[-.]|$)/i);
    if (hasMp4) {
      return {
        key: buildDedupKey("streamable:mp4", host, path, cleanLabel),
        mediaId: mp4IdMatch ? `streamable:${mp4IdMatch[1]}` : "",
        hostType: "Streamable",
        format: "MP4",
        isDirectDownloadable: true,
        isRendition: false,
        priority: 95 + autoBoost,
        url: rawUrl,
        referer: DEFAULT_REFERER,
        label: cleanLabel,
      };
    }
    if (hasM3u8) {
      return {
        key: buildDedupKey("streamable:hls", host, path, cleanLabel),
        mediaId: "",
        hostType: "Streamable",
        format: "HLS",
        isDirectDownloadable: false,
        isRendition: false,
        priority: 88 + autoBoost,
        url: rawUrl,
        referer: DEFAULT_REFERER,
        label: cleanLabel,
      };
    }
    const stEmbed = path.match(/^\/(?:e\/)?([a-z0-9]{4,16})$/i);
    if (
      (host === "streamable.com" || host === "www.streamable.com") &&
      stEmbed &&
      !["ajax", "api", "static", "assets", "login", "signup"].includes(stEmbed[1].toLowerCase())
    ) {
      return {
        key: `streamable:embed:${stEmbed[1]}`,
        mediaId: `streamable:${stEmbed[1]}`,
        hostType: "Streamable",
        format: "Embed",
        isDirectDownloadable: false,
        isRendition: false,
        priority: 50 + autoBoost,
        url: rawUrl,
        referer: DEFAULT_REFERER,
        label: cleanLabel,
      };
    }
    return null;
  }

  // 4. Patreon / generic CDN fallback
  const isPatreonCdn = host.includes("patreonusercontent.com");
  if (isPatreonCdn || allowAnyHost) {
    if (hasM3u8) {
      return {
        key: buildDedupKey("cdn:hls", host, path, cleanLabel),
        mediaId: "",
        hostType: deriveHostType(host),
        format: "HLS",
        isDirectDownloadable: false,
        isRendition: false,
        priority: 85 + autoBoost,
        url: rawUrl,
        referer: DEFAULT_REFERER,
        label: cleanLabel,
      };
    }
    if (hasMp4 || (isPatreonCdn && (isDirectMediaElement || cleanLabel))) {
      return {
        key: buildDedupKey("cdn:mp4", host, path, cleanLabel),
        mediaId: "",
        hostType: deriveHostType(host),
        format: "MP4",
        isDirectDownloadable: true,
        isRendition: false,
        priority: 82 + autoBoost,
        url: rawUrl,
        referer: DEFAULT_REFERER,
        label: cleanLabel,
      };
    }
    if (isDirectMediaElement && !isPatreactionHost(host)) {
      return {
        key: buildDedupKey("cdn:stream", host, path, cleanLabel),
        mediaId: "",
        hostType: deriveHostType(host),
        format: "Stream",
        isDirectDownloadable: false,
        isRendition: false,
        priority: 65 + autoBoost,
        url: rawUrl,
        referer: DEFAULT_REFERER,
        label: cleanLabel,
      };
    }
  }

  return null;
}

const KNOWN_HEIGHTS = new Set([2160, 1440, 1080, 720, 540, 480, 360, 240]);

export function parseQualityMeta(stream) {
  const label = String(stream?.label || "").trim();
  const url = String(stream?.url || "");
  const format = String(stream?.format || "Stream");
  const isRendition = Boolean(stream?.isRendition);

  let height = 0;
  const labelHeightMatch = label.match(/\b(2160|1440|1080|720|540|480|360|240)p?\b/i);
  if (labelHeightMatch) {
    height = Number(labelHeightMatch[1]);
  } else {
    let parsedUrl = null;
    try {
      parsedUrl = new URL(url);
    } catch {
      parsedUrl = null;
    }
    if (parsedUrl) {
      for (const paramKey of ["max_resolution", "resolution", "quality", "height", "res"]) {
        const val = parsedUrl.searchParams.get(paramKey) || "";
        const m = val.match(/(2160|1440|1080|720|540|480|360|240)/);
        if (m) {
          height = Number(m[1]);
          break;
        }
      }
      if (!height) {
        const pathRes = parsedUrl.pathname.match(/(?:^|[/._-])(2160|1440|1080|720|540|480|360|240)p?(?:[/._-]|$)/i);
        if (pathRes && KNOWN_HEIGHTS.has(Number(pathRes[1]))) {
          height = Number(pathRes[1]);
        }
      }
    }
  }

  if (!height) {
    const combined = `${label} ${url}`;
    if (/\b(?:high|uhd|4k|fhd|full\s*hd)\b/i.test(combined)) {
      height = 1080;
    } else if (/\b(?:medium|med|hd)\b/i.test(combined)) {
      height = 720;
    } else if (/\b(?:low|sd|mobile)\b/i.test(combined)) {
      height = 480;
    }
  }

  const isAuto =
    /\bauto\b/i.test(label) ||
    (!height && !isRendition && format === "HLS" && !/[?&](?:max_resolution|resolution|quality)=/i.test(url));

  let qualityScore;
  if (isRendition) {
    qualityScore = 500 + height;
  } else if (height > 0) {
    qualityScore = 3000 + height;
  } else if (isAuto) {
    qualityScore = 3000;
  } else if (format === "Embed") {
    qualityScore = 1500;
  } else {
    qualityScore = 2500;
  }

  let qualityLabel;
  if (label) {
    qualityLabel = label;
  } else if (height > 0) {
    qualityLabel = `${height}p (${format})`;
  } else if (isAuto) {
    qualityLabel = `Auto (${format})`;
  } else {
    qualityLabel = format;
  }

  return {
    height,
    isAuto,
    qualityScore,
    qualityLabel,
  };
}

export function groupStreamsByVideo(streams) {
  if (!Array.isArray(streams) || streams.length === 0) return [];

  const enriched = streams
    .filter((s) => s && s.url)
    .map((s) => ({
      ...s,
      ...parseQualityMeta(s),
    }));

  // First pass: collect groups for items that have an explicit mediaId
  const groupsMap = new Map();
  const ungrouped = [];

  for (const item of enriched) {
    if (item.mediaId) {
      if (!groupsMap.has(item.mediaId)) {
        groupsMap.set(item.mediaId, {
          groupId: item.mediaId,
          hostType: item.hostType || "Stream",
          variants: [],
        });
      }
      groupsMap.get(item.mediaId).variants.push(item);
    } else {
      ungrouped.push(item);
    }
  }

  // Second pass: merge ungrouped items into a unique same-hostType group if one exists,
  // or into a shared page:<hostType> group so quality variants of one video stay in one card.
  for (const item of ungrouped) {
    const hostType = item.hostType || "Stream";
    const matchingExplicit = [...groupsMap.values()].filter((g) => g.hostType === hostType);
    if (matchingExplicit.length === 1) {
      matchingExplicit[0].variants.push(item);
    } else {
      const pageGroupId = `page:${hostType}`;
      if (!groupsMap.has(pageGroupId)) {
        groupsMap.set(pageGroupId, {
          groupId: pageGroupId,
          hostType,
          variants: [],
        });
      }
      groupsMap.get(pageGroupId).variants.push(item);
    }
  }

  const groups = [];
  for (const group of groupsMap.values()) {
    // Deduplicate identical URLs within the group, keeping richer label / higher score
    const byUrl = new Map();
    for (const v of group.variants) {
      const existing = byUrl.get(v.url);
      if (!existing) {
        byUrl.set(v.url, v);
      } else {
        const useNew =
          (v.label && !existing.label) ||
          (Boolean(v.label) === Boolean(existing.label) && v.qualityScore > existing.qualityScore);
        if (useNew) {
          byUrl.set(v.url, {
            ...existing,
            ...v,
            label: v.label || existing.label || "",
            qualityLabel: v.label || existing.label || v.qualityLabel,
            qualityScore: Math.max(v.qualityScore, existing.qualityScore),
          });
        }
      }
    }

    let variants = [...byUrl.values()];
    const hasSafeVariant = variants.some((v) => !v.isRendition);
    if (hasSafeVariant) {
      variants = variants.filter((v) => !v.isRendition || Boolean(v.label));
    }

    variants.sort(
      (a, b) =>
        (b.qualityScore - a.qualityScore) ||
        ((b.priority || 0) - (a.priority || 0)) ||
        ((b.detectedAt || 0) - (a.detectedAt || 0))
    );

    if (variants.length === 0) continue;
    const defaultVariant = variants[0];
    groups.push({
      groupId: group.groupId,
      hostType: defaultVariant.hostType || group.hostType,
      format: defaultVariant.format,
      defaultVariant,
      variants,
    });
  }

  groups.sort(
    (a, b) =>
      (b.defaultVariant.qualityScore - a.defaultVariant.qualityScore) ||
      ((b.defaultVariant.detectedAt || 0) - (a.defaultVariant.detectedAt || 0))
  );

  return groups;
}

const GENERIC_TITLES = new Set([
  "stream link",
  "patreon video link",
  "video player",
  "patreaction",
  "very important",
  "very important:",
  "player",
]);

const GENERIC_CREATORS = new Set([
  "home",
  "creators",
  "creator",
  "login",
  "sign up",
  "signup",
  "patreaction",
  "all posts",
  "posts",
  "watch",
]);

const NON_CREATOR_PREFIX_RE = /^(?:ep\.?|episode|part|pt\.?|watch|full|reaction)\b/i;

export function parseCreatorAndTitle({ rawTitle = "", rawCreator = "", url = "" } = {}) {
  let title = String(rawTitle || "")
    .replace(/\s*[-–|·]\s*Patreaction(?:\.com)?\s*$/i, "")
    .replace(/\s+/g, " ")
    .trim();

  if (GENERIC_TITLES.has(title.toLowerCase())) {
    title = "";
  }

  let creator = String(rawCreator || "")
    .replace(/^@+/, "")
    .replace(/\s+/g, " ")
    .trim();

  if (GENERIC_CREATORS.has(creator.toLowerCase())) {
    creator = "";
  }

  // Fallback: extract "[Creator] Title" or "Creator - Title" when creator is missing
  if (!creator && title) {
    const bracketMatch = title.match(/^\[([^\]]{2,40})\]\s*(.+)$/);
    if (bracketMatch && !NON_CREATOR_PREFIX_RE.test(bracketMatch[1].trim())) {
      creator = bracketMatch[1].trim();
      title = bracketMatch[2].trim();
    } else {
      const sepMatch = title.match(/^([^|\-–]{2,40}?)\s+(?:[-–|])\s+(.+)$/);
      if (sepMatch) {
        const left = sepMatch[1].trim();
        const right = sepMatch[2].trim();
        if (left && right && !NON_CREATOR_PREFIX_RE.test(left)) {
          creator = left;
          title = right;
        }
      }
    }
  }

  // Fallback: derive readable title from non-host URL slug if still empty
  if (!title && url) {
    try {
      const parsed = new URL(url);
      if (!parsed.hostname.toLowerCase().startsWith("host.")) {
        const segs = parsed.pathname.split("/").filter(Boolean);
        const last = segs[segs.length - 1] || "";
        if (last && last.length > 2 && !/^(?:watch|play|stream|video|post|posts)$/i.test(last)) {
          title = decodeURIComponent(last)
            .replace(/[-_]+/g, " ")
            .replace(/\s+/g, " ")
            .trim();
        }
      }
    } catch {
      // ignore invalid URL
    }
  }

  return { creator, title };
}

export function formatAutoFilenameTitle(creator, title) {
  const c = String(creator || "").trim();
  const t = String(title || "").trim();
  if (c && c.toLowerCase() !== "patreaction" && t) {
    if (t.toLowerCase().startsWith(c.toLowerCase())) {
      return t;
    }
    return `${c} - ${t}`;
  }
  return t || c || "";
}
