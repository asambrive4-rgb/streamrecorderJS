// 역할: 다운로드·분석 작업 활성 상태 집합 및 상태 배지 규격 상수

export type BadgeTone = "muted" | "accent" | "green" | "amber" | "red";

export const ACTIVE_JOB_STATUSES = new Set([
  "queued",
  "preparing",
  "downloading",
  "muxing",
]);

export const JOB_STATUS_BADGE: Record<string, { label: string; tone: BadgeTone }> = {
  queued: { label: "대기 중", tone: "muted" },
  preparing: { label: "분석 중", tone: "accent" },
  downloading: { label: "다운로드 중", tone: "accent" },
  muxing: { label: "MP4 병합 중", tone: "amber" },
  completed: { label: "완료", tone: "green" },
  failed: { label: "실패", tone: "red" },
  cancelled: { label: "취소됨", tone: "muted" },
};

export const VOD_CARD_STATUS_BADGE: Record<string, { label: string; tone: BadgeTone }> = {
  analyzing: { label: "분석 중", tone: "accent" },
  alive: { label: "생존", tone: "green" },
  muted: { label: "음소거", tone: "amber" },
  blocked_403: { label: "접근 제한", tone: "red" },
  expired: { label: "만료/불가", tone: "muted" },
};
