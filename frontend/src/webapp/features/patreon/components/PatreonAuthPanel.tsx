// 역할: Patreon 계정 인증 상태 표시 및 로그인/확인 액션 카드 컴포넌트

import { Badge, Button, Panel } from "@/shared/components/ui";
import { cn } from "@/shared/utils/cn";
import type { PatreonAuthState } from "@/webapp/types";

export function PatreonAuthPanel({
  auth,
  onAuthAction,
}: {
  auth: PatreonAuthState;
  onAuthAction: (endpoint: "login" | "cancel-login" | "verify") => void | Promise<void>;
}) {
  const isAuthed = Boolean(auth?.authenticated);

  return (
    <Panel className={cn(isAuthed ? "order-2" : "order-1")}>
      {isAuthed ? (
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            <span className="w-2 h-2 rounded-full bg-[var(--status-green)] shrink-0" />
            <span className="text-[12.5px] font-semibold truncate">{auth.user_name || "Patreon"} 연동됨</span>
          </div>
          <div className="flex items-center gap-1.5">
            <Button size="xs" variant="ghost" onClick={() => void onAuthAction("verify")}>
              확인
            </Button>
            <Button size="xs" variant="secondary" onClick={() => void onAuthAction("login")}>
              재로그인
            </Button>
          </div>
        </div>
      ) : (
        <div className="flex flex-col gap-2.5">
          <div className="flex items-center justify-between gap-2">
            <strong className="text-[13.5px]">Patreon 계정 연동</strong>
            <Badge
              tone={
                auth?.status === "logging_in"
                  ? "accent"
                  : auth?.status === "expired"
                    ? "red"
                    : "amber"
              }
            >
              {auth?.status === "logging_in"
                ? "로그인 대기 중"
                : auth?.status === "expired"
                  ? "세션 만료"
                  : "인증 필요"}
            </Badge>
          </div>
          <p className="text-[12px] text-[var(--text-secondary)] m-0 leading-relaxed">
            {auth?.message || "전용 브라우저 창으로 Patreon에 로그인하면 자동으로 쿠키가 연동됩니다."}
          </p>
          <div className="flex flex-wrap items-center gap-2">
            {auth?.status === "logging_in" ? (
              <Button size="sm" variant="danger" onClick={() => void onAuthAction("cancel-login")}>
                로그인 창 닫기
              </Button>
            ) : (
              <Button size="sm" variant="primary" onClick={() => void onAuthAction("login")}>
                {auth?.status === "expired" ? "인증 갱신 (다시 로그인)" : "Patreon 로그인"}
              </Button>
            )}
            <Button size="sm" variant="secondary" onClick={() => void onAuthAction("verify")}>
              확인
            </Button>
          </div>
        </div>
      )}
    </Panel>
  );
}
