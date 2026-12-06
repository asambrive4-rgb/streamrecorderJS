// 역할: 라이브러리 상단 MP4 변환 진행 배너 및 선택/전체 변환 액션 바 컴포넌트

import { Badge, Button, Panel, ProgressBar } from "@/shared/components/ui";
import type { ConverterStatus } from "@/webapp/types";

interface ConverterBannerProps {
  converter: ConverterStatus;
  onCancel: () => void | Promise<void>;
}

export function ConverterStatusBanner({ converter, onCancel }: ConverterBannerProps) {
  if (!converter?.is_converting) return null;
  const pct = Math.min(100, Math.max(0, Number(converter.progress || 0)));

  return (
    <Panel className="border-[rgba(48,164,108,0.4)] bg-[var(--status-green-tint)] gap-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          <Badge tone="green">MP4 변환 중</Badge>
          <span className="font-semibold text-[13px] truncate">{converter.current_file}</span>
        </div>
        <div className="flex items-center gap-2 text-[12px] tabular">
          <span>
            {converter.speed || ""} · {converter.done_count ?? 0}/{converter.total_count ?? 0}
          </span>
          <Button size="xs" variant="danger" onClick={() => void onCancel()}>
            중지
          </Button>
        </div>
      </div>
      <ProgressBar value={pct} tone="green" className="bg-black/20" />
    </Panel>
  );
}

interface ConverterActionBarProps {
  unconvertedCount: number;
  selectedCount: number;
  onConvertSelected: () => void | Promise<void>;
  onConvertAll: () => void | Promise<void>;
}

export function ConverterActionBar({
  unconvertedCount,
  selectedCount,
  onConvertSelected,
  onConvertAll,
}: ConverterActionBarProps) {
  if (unconvertedCount === 0 && selectedCount === 0) return null;

  return (
    <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--bg-inset)]">
      <span className="text-[12.5px] text-[var(--text-secondary)] tabular">
        미변환 TS {unconvertedCount}개 · 선택됨 {selectedCount}개
      </span>
      <div className="flex items-center gap-2">
        <Button size="xs" variant="secondary" disabled={selectedCount === 0} onClick={() => void onConvertSelected()}>
          선택 변환 ({selectedCount})
        </Button>
        <Button size="xs" variant="primary" disabled={unconvertedCount === 0} onClick={() => void onConvertAll()}>
          전체 MP4 변환
        </Button>
      </div>
    </div>
  );
}
