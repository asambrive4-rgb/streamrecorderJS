import { apiRequest } from "@/shared/api/client";
import { useToast } from "@/shared/components/ui/ToastProvider";
import { WatchlistView } from "@/shared/components/watchlist/WatchlistView";
import type { UnifiedState } from "@/webapp/types";

export function WatchlistTab({
  state,
  isActive,
  isBlocked,
}: {
  state: UnifiedState;
  isActive: () => boolean;
  isBlocked: () => boolean;
}) {
  const { showToast } = useToast();

  return (
    <WatchlistView
      externalState={state.watchlist}
      extraStreamers={state.streamers.map((s) => s.name || s.id)}
      isActive={isActive}
      isBlocked={isBlocked}
      onOpenLocal={async (item) => {
        try {
          await apiRequest("/api/watchlist/open-local", {
            method: "POST",
            body: { path: item.url },
          });
        } catch (err: any) {
          showToast(err?.message || "로컬 파일을 열 수 없습니다.", "err");
        }
      }}
    />
  );
}
