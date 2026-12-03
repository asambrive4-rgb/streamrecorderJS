import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import type { MediaStreamerChip, MediaVideoItem } from "@/media/types";
import { ArchiveView } from "./ArchiveView";

function makeVideo(overrides: Partial<MediaVideoItem>): MediaVideoItem {
  const id = overrides.id ?? "vid-1";
  return {
    id,
    filename: `${id}.mp4`,
    title: overrides.title ?? `Video ${id}`,
    streamer_id: overrides.streamer_id ?? "shroud",
    streamer_name: overrides.streamer_name ?? "shroud",
    date: "2026-12-01",
    sort_ts: overrides.sort_ts ?? 1796100000,
    size_bytes: 1024 * 1024 * 100,
    duration: 3600,
    position: 0,
    updated_at: 0,
    stream_url: `/api/stream/${id}`,
    thumb_url: `/api/thumb/${id}`,
    preview_url: `/api/preview/${id}`,
    muted_ranges: [],
    ...overrides,
  };
}

const sampleStreamers: MediaStreamerChip[] = [
  { id: "shroud", name: "shroud", count: 2 },
  { id: "zukivors", name: "주키보스", count: 2 },
];

describe("ArchiveView recently played row", () => {
  afterEach(() => {
    cleanup();
  });

  it("renders only the single most recently played video in a separate top row", () => {
    const now = Math.floor(Date.now() / 1000);
    const videos: MediaVideoItem[] = [
      makeVideo({ id: "v-new", title: "가장 최신 업로드", sort_ts: 400, updated_at: 0 }),
      makeVideo({
        id: "v-old-played",
        title: "예전 영상이지만 방금 재생",
        sort_ts: 100,
        position: 120,
        updated_at: now - 30,
      }),
      makeVideo({
        id: "v-mid-played",
        title: "어제 재생한 영상",
        streamer_id: "zukivors",
        streamer_name: "주키보스",
        sort_ts: 200,
        position: 45,
        updated_at: now - 3600,
      }),
    ];

    render(
      <ArchiveView
        streamers={sampleStreamers}
        videos={videos}
        selectedStreamer="all"
        onSelectStreamer={vi.fn()}
        searchQuery=""
        sortOrder="oldest"
        onOpenVideo={vi.fn()}
        onDeleteVideo={vi.fn()}
      />,
    );

    const recentSection = screen.getByRole("region", { name: "최근 재생한 영상" });
    expect(within(recentSection).getAllByRole("article")).toHaveLength(1);
    expect(within(recentSection).getByText("예전 영상이지만 방금 재생")).toBeTruthy();
    expect(within(recentSection).queryByText("어제 재생한 영상")).toBeNull();
    expect(within(recentSection).queryByText("가장 최신 업로드")).toBeNull();

    // Ensure the recent section appears before streamer filter chips (topmost in archive)
    const allChip = screen.getByRole("button", { name: /전체/ });
    expect(
      Boolean(recentSection.compareDocumentPosition(allChip) & Node.DOCUMENT_POSITION_FOLLOWING),
    ).toBe(true);
  });

  it("does not render the recently played row when no videos have playback history", () => {
    const videos = [
      makeVideo({ id: "v1", title: "미재생 1", updated_at: 0 }),
      makeVideo({ id: "v2", title: "미재생 2", updated_at: null }),
    ];

    render(
      <ArchiveView
        streamers={sampleStreamers}
        videos={videos}
        selectedStreamer="all"
        onSelectStreamer={vi.fn()}
        searchQuery=""
        sortOrder="newest"
        onOpenVideo={vi.fn()}
        onDeleteVideo={vi.fn()}
      />,
    );

    expect(screen.queryByRole("region", { name: "최근 재생한 영상" })).toBeNull();
  });

  it("hides the recently played row while searching", () => {
    const now = Math.floor(Date.now() / 1000);
    const videos = [
      makeVideo({ id: "v-1", title: "영상 1", sort_ts: 1000, updated_at: now - 120 }),
      makeVideo({ id: "v-2", title: "영상 2", sort_ts: 1001, updated_at: now - 30 }),
    ];

    const { rerender } = render(
      <ArchiveView
        streamers={sampleStreamers}
        videos={videos}
        selectedStreamer="all"
        onSelectStreamer={vi.fn()}
        searchQuery=""
        sortOrder="newest"
        onOpenVideo={vi.fn()}
        onDeleteVideo={vi.fn()}
      />,
    );

    const recentSection = screen.getByRole("region", { name: "최근 재생한 영상" });
    expect(within(recentSection).getAllByRole("article")).toHaveLength(1);
    expect(within(recentSection).getByText("영상 2")).toBeTruthy();

    rerender(
      <ArchiveView
        streamers={sampleStreamers}
        videos={videos}
        selectedStreamer="all"
        onSelectStreamer={vi.fn()}
        searchQuery="영상 1"
        sortOrder="newest"
        onOpenVideo={vi.fn()}
        onDeleteVideo={vi.fn()}
      />,
    );

    expect(screen.queryByRole("region", { name: "최근 재생한 영상" })).toBeNull();
  });

  it("opens and deletes the video from the recently played row", () => {
    const onOpenVideo = vi.fn();
    const onDeleteVideo = vi.fn();
    const video = makeVideo({
      id: "v-recent",
      title: "최근 재생 클릭 테스트",
      position: 90,
      updated_at: Math.floor(Date.now() / 1000) - 10,
    });

    render(
      <ArchiveView
        streamers={sampleStreamers}
        videos={[video]}
        selectedStreamer="all"
        onSelectStreamer={vi.fn()}
        searchQuery=""
        sortOrder="newest"
        onOpenVideo={onOpenVideo}
        onDeleteVideo={onDeleteVideo}
      />,
    );

    const recentSection = screen.getByRole("region", { name: "최근 재생한 영상" });
    fireEvent.click(within(recentSection).getByRole("button", { name: "최근 재생 클릭 테스트" }));
    expect(onOpenVideo).toHaveBeenCalledWith(video);

    fireEvent.click(within(recentSection).getByRole("button", { name: "영상 삭제" }));
    expect(onDeleteVideo).toHaveBeenCalledWith(video);
  });
});
