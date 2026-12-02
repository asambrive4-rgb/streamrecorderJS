import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import type { MediaVideoItem } from "@/media/types";
import { PlayerOverlay, __resetInputModeForTests } from "./PlayerOverlay";

vi.mock("@/shared/api/client", () => ({
  apiRequest: vi.fn().mockResolvedValue({}),
}));

const sampleVideo: MediaVideoItem = {
  id: "vid-1",
  filename: "sample_stream.mp4",
  title: "모바일 테스트 방송",
  streamer_id: "zukivors",
  streamer_name: "주키보스",
  date: "2026-12-02",
  sort_ts: 1796200000,
  size_bytes: 1024 * 1024 * 120,
  duration: 120,
  position: 0,
  stream_url: "/api/stream/vid-1",
  thumb_url: "/api/thumb/vid-1",
  preview_url: "/api/preview/vid-1",
  muted_ranges: [],
};

function installMatchMedia(coarse: boolean) {
  Object.defineProperty(window, "matchMedia", {
    writable: true,
    configurable: true,
    value: vi.fn().mockImplementation((query: string) => ({
      matches: query === "(pointer: coarse)" ? coarse : false,
      media: query,
      onchange: null,
      addListener: vi.fn(),
      removeListener: vi.fn(),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn(),
    })),
  });
}

function dispatchPointer(
  target: Element,
  type: "pointerdown" | "pointermove" | "pointerup" | "pointercancel",
  init: {
    pointerId?: number;
    pointerType?: string;
    clientX?: number;
    clientY?: number;
    button?: number;
  },
) {
  const EventCtor = typeof PointerEvent !== "undefined" ? PointerEvent : MouseEvent;
  const ev = new EventCtor(type, {
    bubbles: true,
    cancelable: true,
    clientX: init.clientX ?? 0,
    clientY: init.clientY ?? 0,
    button: init.button ?? 0,
  });
  Object.defineProperty(ev, "pointerId", { value: init.pointerId ?? 1 });
  Object.defineProperty(ev, "pointerType", { value: init.pointerType ?? "touch" });
  act(() => {
    target.dispatchEvent(ev);
  });
}

describe("PlayerOverlay mobile UX", () => {
  beforeEach(() => {
    __resetInputModeForTests();
    installMatchMedia(true);
    vi.spyOn(HTMLMediaElement.prototype, "load").mockImplementation(() => {});
    vi.spyOn(HTMLMediaElement.prototype, "play").mockImplementation(() => Promise.resolve());
    vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {});
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({ ok: false, blob: async () => new Blob() }),
    );
  });

  afterEach(() => {
    vi.useRealTimers();
    cleanup();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  function renderPlayer() {
    return render(
      <PlayerOverlay
        videoItem={sampleVideo}
        prefs={{ playbackRate: 1.0, volume: 1.0 }}
        onClose={vi.fn()}
        onDeleteVideo={vi.fn()}
        onPrefsUpdated={vi.fn()}
        onProgressUpdated={vi.fn()}
      />,
    );
  }

  it("initializes touch mode on coarse pointer devices and renders touch HUD controls", () => {
    const { container } = renderPlayer();
    const stage = container.querySelector("[data-input-mode]");
    expect(stage?.getAttribute("data-input-mode")).toBe("touch");

    expect(screen.getByRole("button", { name: "-5초" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "재생" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "+5초" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "화면 잠금" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "화면 회전" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "화면 채우기" })).toBeTruthy();
  });

  it("applies touch-none on video element to prevent browser gesture hijacking", () => {
    const { container } = renderPlayer();
    const video = container.querySelector("video");
    expect(video).toBeTruthy();
    expect(video?.className).toContain("touch-none");
  });

  it("locks HUD, blocks swipe and double-tap seek while locked, and shows unlock button on tap", () => {
    vi.useFakeTimers();
    const { container } = renderPlayer();
    const video = container.querySelector("video") as HTMLVideoElement;
    const stage = container.querySelector("[data-input-mode]") as HTMLElement;

    vi.spyOn(stage, "getBoundingClientRect").mockReturnValue({
      left: 0,
      top: 0,
      right: 400,
      bottom: 800,
      width: 400,
      height: 800,
      x: 0,
      y: 0,
      toJSON: () => ({}),
    });

    fireEvent.click(screen.getByRole("button", { name: "화면 잠금" }));
    expect(screen.getByRole("button", { name: "잠금 해제" })).toBeTruthy();

    // Let temporary unlock button auto-hide
    act(() => {
      vi.advanceTimersByTime(2600);
    });
    expect(screen.queryByRole("button", { name: "잠금 해제" })).toBeNull();

    // Swipe horizontally on video while locked — should NOT trigger seek gesture feedback
    dispatchPointer(video, "pointerdown", { pointerId: 11, pointerType: "touch", clientX: 100, clientY: 300 });
    dispatchPointer(video, "pointermove", { pointerId: 11, pointerType: "touch", clientX: 250, clientY: 300 });
    expect(screen.queryByText(/\+.*초/)).toBeNull();
    dispatchPointer(video, "pointerup", { pointerId: 11, pointerType: "touch", clientX: 250, clientY: 300 });

    // Double tap right edge while locked — should NOT seek, only show unlock button
    dispatchPointer(video, "pointerdown", { pointerId: 12, pointerType: "touch", clientX: 350, clientY: 300 });
    dispatchPointer(video, "pointerup", { pointerId: 12, pointerType: "touch", clientX: 350, clientY: 300 });
    dispatchPointer(video, "pointerdown", { pointerId: 13, pointerType: "touch", clientX: 350, clientY: 300 });
    dispatchPointer(video, "pointerup", { pointerId: 13, pointerType: "touch", clientX: 350, clientY: 300 });

    expect(video.currentTime).toBe(0);
    expect(screen.queryByText("+5초")).toBeNull();
    expect(screen.getByRole("button", { name: "잠금 해제" })).toBeTruthy();

    vi.useRealTimers();
  });

  it("toggles video screen fit between object-contain and object-cover", () => {
    const { container } = renderPlayer();
    const video = container.querySelector("video") as HTMLVideoElement;
    expect(video.className).toContain("object-contain");

    fireEvent.click(screen.getByRole("button", { name: "화면 채우기" }));
    expect(video.className).toContain("object-cover");
    expect(screen.getByRole("button", { name: "화면 맞춤" })).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "화면 맞춤" }));
    expect(video.className).toContain("object-contain");
  });

  it("updates displayed time live while dragging seekbar and cleans up on pointercancel", () => {
    const { container } = renderPlayer();
    const timeDisplay = screen.getByText("00:00 / 02:00");
    const seekWrap = container.querySelector(".h-10.sm\\:h-7") as HTMLElement;
    expect(seekWrap).toBeTruthy();

    vi.spyOn(seekWrap, "getBoundingClientRect").mockReturnValue({
      left: 0,
      top: 0,
      right: 200,
      bottom: 40,
      width: 200,
      height: 40,
      x: 0,
      y: 0,
      toJSON: () => ({}),
    });

    dispatchPointer(seekWrap, "pointerdown", { pointerId: 21, pointerType: "touch", clientX: 50, clientY: 20 });
    expect(timeDisplay.textContent).toBe("00:30 / 02:00");

    dispatchPointer(seekWrap, "pointermove", { pointerId: 21, pointerType: "touch", clientX: 100, clientY: 20 });
    expect(timeDisplay.textContent).toBe("01:00 / 02:00");

    // pointercancel should revert dragTimeSec cleanly without committing seek
    dispatchPointer(seekWrap, "pointercancel", { pointerId: 21, pointerType: "touch", clientX: 100, clientY: 20 });
    expect(timeDisplay.textContent).toBe("00:00 / 02:00");
    const video = container.querySelector("video") as HTMLVideoElement;
    expect(video.currentTime).toBe(0);
  });
});
