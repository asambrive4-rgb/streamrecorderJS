import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { ToastProvider } from "@/shared/components/ui/ToastProvider";
import { Topbar } from "@/webapp/components/Topbar";
import type { RecordingSession, StreamerProfile, UnifiedState } from "@/webapp/types";
import {
  getSessionCurrentBytes,
  getSessionElapsedHms,
  getSessionPartNumber,
  getSessionSavedPartsCount,
  getSessionTotalBytes,
  getStreamerGame,
  getStreamerViewers,
  isSessionActivelyRecording,
  resolveStreamerStatus,
  sortStreamersByStatus,
  summarizeLiveCounts,
} from "./liveState";
import { LiveTab } from "./LiveTab";

function makeStreamer(overrides: Partial<StreamerProfile>): StreamerProfile {
  return {
    id: overrides.id ?? "streamer_a",
    name: overrides.name ?? "Streamer A",
    color: "#6B8EF2",
    is_live: false,
    ...overrides,
  };
}

function makeSession(overrides: Partial<RecordingSession>): RecordingSession {
  return {
    streamer_id: overrides.streamer_id ?? "streamer_a",
    state: "waiting",
    is_running: true,
    is_actively_recording: false,
    part_number: 1,
    saved_parts_count: 0,
    elapsed_sec: 0,
    elapsed_hms: "00:00:00",
    part_elapsed_sec: 0,
    part_elapsed_hms: "00:00:00",
    current_file_name: "",
    current_file_bytes: 0,
    total_session_bytes: 0,
    can_split: false,
    ...overrides,
  };
}

function makeState(overrides: Partial<UnifiedState> = {}): UnifiedState {
  return {
    app: "streamrecorderJS-unified",
    config: {
      quality: "best",
      segment_duration: "01:00:00",
      use_adblock_proxy: true,
      auto_convert_mp4: true,
    },
    selected_streamer_id: "streamer_a",
    streamers: [],
    recordings: [],
    logs: [],
    converter: { is_converting: false },
    vod_cards: [],
    vod_jobs: [],
    patreon_auth: {
      status: "unauthenticated",
      authenticated: false,
      user_name: "",
      email: "",
      message: "",
    },
    patreon_jobs: [],
    patreon_creators: [],
    patreon_disk: {},
    watchlist: {
      items: [],
      folders: [],
      streamers: [],
      settings: { view: "list", sort: "manual", auto_add_on_paste: true },
    },
    media_server: {
      running: false,
      port: 8800,
      pc_url: "http://127.0.0.1:8800",
      hotspot_url: "http://192.168.137.1:8800",
      primary_url: "http://127.0.0.1:8800",
      autostart: false,
    },
    recorder_server: { url: "http://127.0.0.1:8765" },
    disk: {},
    tools: {
      streamlink: "streamlink.exe",
      ffmpeg: "ffmpeg.exe",
      ffprobe: "ffprobe.exe",
      yt_dlp: "yt-dlp.exe",
    },
    ...overrides,
  };
}

function renderLiveTab(state: UnifiedState) {
  return render(
    <ToastProvider>
      <LiveTab
        state={state}
        onOptimisticSelect={vi.fn()}
        onJumpSettings={vi.fn()}
        onRefreshState={vi.fn()}
      />
    </ToastProvider>,
  );
}

function renderTopbar(state: UnifiedState) {
  return render(
    <ToastProvider>
      <Topbar
        state={state}
        activeTab="live"
        onSelectTab={vi.fn()}
        sseStatus="online"
        resolvedTheme="dark"
        onToggleTheme={vi.fn()}
        onSafeRestart={vi.fn()}
        onSafeShutdown={vi.fn()}
        onRefreshState={vi.fn()}
      />
    </ToastProvider>,
  );
}

describe("liveState helpers", () => {
  it("extracts real backend recording and streamer fields accurately", () => {
    const rec = makeSession({
      streamer_id: "zukivors",
      state: "recording",
      is_actively_recording: true,
      elapsed_hms: "01:23:45",
      current_file_bytes: 524288000,
      part_number: 2,
      saved_parts_count: 1,
      total_session_bytes: 1073741824,
    });
    const streamer = makeStreamer({
      id: "zukivors",
      is_live: true,
      viewers: 1540,
      game: "Just Chatting",
    });

    expect(isSessionActivelyRecording(rec)).toBe(true);
    expect(getSessionElapsedHms(rec)).toBe("01:23:45");
    expect(getSessionCurrentBytes(rec)).toBe(524288000);
    expect(getSessionTotalBytes(rec)).toBe(1073741824);
    expect(getSessionPartNumber(rec)).toBe(2);
    expect(getSessionSavedPartsCount(rec)).toBe(1);
    expect(getStreamerViewers(streamer)).toBe(1540);
    expect(getStreamerGame(streamer)).toBe("Just Chatting");
  });

  it("resolves all 6 status kinds, sorts stably by priority, and summarizes counts", () => {
    const offline = makeStreamer({ id: "off", is_live: false });
    const checking = makeStreamer({ id: "chk", is_live: null });
    const liveUnrec = makeStreamer({ id: "live1", is_live: true, viewers: 800 });
    const waitingOffline = makeStreamer({ id: "wait1", is_live: false });
    const waitingConnecting = makeStreamer({ id: "wait2", is_live: true });
    const recording = makeStreamer({ id: "rec1", is_live: false });

    const recMap = new Map<string, RecordingSession>([
      ["wait1", makeSession({ streamer_id: "wait1", state: "waiting", is_actively_recording: false })],
      ["wait2", makeSession({ streamer_id: "wait2", state: "waiting", is_actively_recording: false })],
      [
        "rec1",
        makeSession({
          streamer_id: "rec1",
          state: "recording",
          is_actively_recording: true,
          elapsed_hms: "00:10:00",
          current_file_bytes: 1024,
        }),
      ],
    ]);

    expect(resolveStreamerStatus(recording, recMap.get("rec1"))).toBe("recording");
    expect(resolveStreamerStatus(waitingConnecting, recMap.get("wait2"))).toBe("waiting_connecting");
    expect(resolveStreamerStatus(waitingOffline, recMap.get("wait1"))).toBe("waiting");
    expect(resolveStreamerStatus(liveUnrec, undefined)).toBe("live_unrecorded");
    expect(resolveStreamerStatus(offline, undefined)).toBe("offline");
    expect(resolveStreamerStatus(checking, undefined)).toBe("checking");

    const sorted = sortStreamersByStatus(
      [offline, checking, liveUnrec, waitingOffline, waitingConnecting, recording],
      recMap,
    );
    expect(sorted.map((s) => s.id)).toEqual(["rec1", "wait2", "live1", "wait1", "chk", "off"]);

    const summary = summarizeLiveCounts(sorted, recMap);
    expect(summary).toEqual({
      recordingCount: 1,
      waitingCount: 2,
      liveUnrecordedCount: 1,
      liveTotalCount: 3,
      offlineCount: 1,
    });
  });
});

describe("LiveTab and Topbar state visualization", () => {
  afterEach(() => {
    cleanup();
  });

  it("displays active recording metrics and stop CTA instead of standby/offline when recording", () => {
    const state = makeState({
      selected_streamer_id: "zukivors",
      streamers: [
        makeStreamer({
          id: "zukivors",
          name: "주키보스",
          is_live: false, // stale Twitch poll before refresh
          stream_title: "실시간 테스트 방송",
          game: "VALORANT",
        }),
      ],
      recordings: [
        makeSession({
          streamer_id: "zukivors",
          state: "recording",
          is_actively_recording: true,
          elapsed_hms: "01:23:45",
          part_elapsed_hms: "00:23:45",
          current_file_bytes: 524288000,
          current_file_name: "zukivors_20261206_180000_part02.ts",
          part_number: 2,
          saved_parts_count: 1,
          total_session_bytes: 1073741824,
          can_split: true,
        }),
      ],
    });

    renderLiveTab(state);

    expect(screen.getByText("REC")).toBeTruthy();
    expect(screen.getAllByText("녹화 중").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("01:23:45")).toBeTruthy();
    expect(screen.getByText("500 MB")).toBeTruthy();
    expect(screen.getByText("1.0 GB")).toBeTruthy();
    expect(screen.getByText("Part #02")).toBeTruthy();
    expect(screen.getByRole("button", { name: "녹화 종료" })).toBeTruthy();
    expect(screen.queryByText("방송 대기 중")).toBeNull();
    expect(screen.queryByText("오프라인")).toBeNull();
  });

  it("displays waiting standby panel and cancel CTA when waiting on offline channel", () => {
    const state = makeState({
      selected_streamer_id: "shroud",
      streamers: [makeStreamer({ id: "shroud", name: "shroud", is_live: false })],
      recordings: [
        makeSession({
          streamer_id: "shroud",
          state: "waiting",
          is_actively_recording: false,
        }),
      ],
    });

    renderLiveTab(state);

    expect(screen.getByText("대기")).toBeTruthy();
    expect(screen.getAllByText("방송 대기 중").length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText("Part #01 대기")).toBeTruthy();
    expect(screen.getByText(/새 방송이 켜지면 Part #01부터/)).toBeTruthy();
    expect(screen.getByRole("button", { name: "대기 취소" })).toBeTruthy();
    expect(screen.queryByText("녹화 경과 시간")).toBeNull();
    expect(screen.queryByText("00:00:00")).toBeNull();
  });

  it("displays inter-part transition guidance when saved_parts_count > 0 during segment switch", () => {
    const state = makeState({
      selected_streamer_id: "shroud",
      streamers: [makeStreamer({ id: "shroud", name: "shroud", is_live: false })],
      recordings: [
        makeSession({
          streamer_id: "shroud",
          state: "waiting",
          is_actively_recording: false,
          part_number: 3,
          saved_parts_count: 2,
          total_session_bytes: 536870912,
        }),
      ],
    });

    renderLiveTab(state);

    expect(screen.getByText("다음 파트 전환 중")).toBeTruthy();
    expect(screen.getByText("다음 파트 연결 확인 중")).toBeTruthy();
    expect(screen.getByText(/Part #03.*자동으로 Part #01 대기로 전환/)).toBeTruthy();
    expect(screen.queryByText(/재방송 시 이어서/)).toBeNull();
  });

  it("displays recent broadcast time in both sidebar and hero while waiting", () => {
    const twoHoursAgoIso = new Date(Date.now() - 2 * 60 * 60 * 1000).toISOString();
    const state = makeState({
      selected_streamer_id: "shroud",
      streamers: [
        makeStreamer({
          id: "shroud",
          name: "shroud",
          is_live: false,
          last_broadcast_at: twoHoursAgoIso,
        }),
      ],
      recordings: [
        makeSession({
          streamer_id: "shroud",
          state: "waiting",
          is_actively_recording: false,
        }),
      ],
    });

    renderLiveTab(state);

    expect(screen.getByText("방송 대기 중 · 최근 2시간 전")).toBeTruthy();
    expect(screen.getByText("최근 방송 2시간 전")).toBeTruthy();
    expect(
      screen.getByText("최근 방송 2시간 전 · 방송이 켜지면 Part #01부터 새로 자동 녹화를 시작합니다."),
    ).toBeTruthy();
    expect(screen.getByText("Part #01 대기")).toBeTruthy();
    expect(screen.getByRole("button", { name: "대기 취소" })).toBeTruthy();
  });

  it("displays connecting state when waiting session detects live broadcast", () => {
    const state = makeState({
      selected_streamer_id: "shroud",
      streamers: [makeStreamer({ id: "shroud", name: "shroud", is_live: true, viewers: 12000 })],
      recordings: [
        makeSession({
          streamer_id: "shroud",
          state: "waiting",
          is_actively_recording: false,
        }),
      ],
    });

    renderLiveTab(state);

    expect(screen.getByText("연결")).toBeTruthy();
    expect(screen.getAllByText("LIVE · 스트림 연결 중").length).toBeGreaterThanOrEqual(2);
    expect(screen.getByRole("button", { name: "대기 취소" })).toBeTruthy();
  });

  it("displays live unrecorded state with viewer count, game, title, and start CTA", () => {
    const state = makeState({
      selected_streamer_id: "roldy",
      streamers: [
        makeStreamer({
          id: "roldy",
          name: "Roldy",
          is_live: true,
          viewers: 1540,
          game: "Just Chatting",
          stream_title: "오늘 방송",
        }),
      ],
      recordings: [],
    });

    renderLiveTab(state);

    expect(screen.getByText("LIVE")).toBeTruthy();
    expect(screen.getByText("방송 켜짐 (LIVE)")).toBeTruthy();
    expect(screen.getByText("미녹화")).toBeTruthy();
    expect(screen.getByText("1,540명")).toBeTruthy();
    expect(screen.getByText("[Just Chatting]")).toBeTruthy();
    expect(screen.getByText("오늘 방송")).toBeTruthy();
    expect(screen.getByRole("button", { name: "녹화 시작" })).toBeTruthy();
  });

  it("displays offline state and standby start CTA when offline without recording", () => {
    const state = makeState({
      selected_streamer_id: "off1",
      streamers: [makeStreamer({ id: "off1", name: "Offline Channel", is_live: false })],
      recordings: [],
    });

    renderLiveTab(state);

    expect(screen.getAllByText("오프라인").length).toBeGreaterThanOrEqual(2);
    expect(screen.getByRole("button", { name: "방송 대기 시작" })).toBeTruthy();
  });

  it("shows REC / 대기 / LIVE prioritized badge in Topbar live tab", () => {
    const recState = makeState({
      streamers: [
        makeStreamer({ id: "s1", is_live: true }),
        makeStreamer({ id: "s2", is_live: false }),
      ],
      recordings: [
        makeSession({ streamer_id: "s1", state: "recording", is_actively_recording: true }),
        makeSession({ streamer_id: "s2", state: "waiting", is_actively_recording: false }),
      ],
    });
    const { unmount } = renderTopbar(recState);
    expect(screen.getByText("REC 1")).toBeTruthy();
    unmount();

    const waitState = makeState({
      streamers: [makeStreamer({ id: "s2", is_live: false })],
      recordings: [
        makeSession({ streamer_id: "s2", state: "waiting", is_actively_recording: false }),
      ],
    });
    const { unmount: unmount2 } = renderTopbar(waitState);
    expect(screen.getByText("대기 1")).toBeTruthy();
    unmount2();

    const liveState = makeState({
      streamers: [makeStreamer({ id: "s1", is_live: true })],
      recordings: [],
    });
    renderTopbar(liveState);
    expect(screen.getByText("LIVE 1")).toBeTruthy();
  });
});
