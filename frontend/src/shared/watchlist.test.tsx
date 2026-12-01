import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { readTabFromHash } from "@/shared/hooks/useHashTab";
import {
  isLikelyWatchlistInput,
  isLocalPath,
  previewParseInput,
} from "@/shared/components/watchlist/watchlistHelpers";
import { ToastProvider } from "@/shared/components/ui/ToastProvider";
import { Button } from "@/shared/components/ui/Button";

describe("shared frontend helpers & UI", () => {
  it("parses hash tabs with optional tab- prefix and fallback", () => {
    const tabs = ["live", "vod", "patreon", "library", "watchlist", "settings"] as const;
    expect(readTabFromHash(tabs, "live", "#vod")).toBe("vod");
    expect(readTabFromHash(tabs, "live", "#tab-patreon")).toBe("patreon");
    expect(readTabFromHash(tabs, "live", "#invalid")).toBe("live");
    expect(readTabFromHash(tabs, "live", "")).toBe("live");
  });

  it("detects YouTube, Patreon, Twitch, and local video paths", () => {
    const yt = previewParseInput("https://youtu.be/dQw4w9WgXcQ?list=PL123");
    expect(yt.platform).toBe("youtube");
    expect(yt.isPlaylist).toBe(true);
    expect(yt.thumbnail).toContain("hqdefault.jpg");

    const pat = previewParseInput("https://www.patreon.com/c/creatorA/collections/123");
    expect(pat.platform).toBe("patreon");
    expect(pat.channel).toBe("creatorA");
    expect(pat.isPlaylist).toBe(true);

    const loc = previewParseInput("recordings/zukivors/clip.mp4");
    expect(loc.platform).toBe("streamrecorderJS");
    expect(isLocalPath("recordings/zukivors/clip.mp4")).toBe(true);
    expect(isLikelyWatchlistInput("https://www.twitch.tv/zukivors")).toBe(true);
  });

  it("renders ToastProvider and Button cleanly", () => {
    render(
      <ToastProvider>
        <Button variant="primary">테스트 버튼</Button>
      </ToastProvider>,
    );
    expect(screen.getByRole("button", { name: "테스트 버튼" })).toBeTruthy();
  });
});
