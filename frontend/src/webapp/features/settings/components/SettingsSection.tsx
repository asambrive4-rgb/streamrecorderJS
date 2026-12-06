// 역할: 설정 화면의 공통 섹션 카드, 스위치 행 및 필드 라벨 래퍼 컴포넌트

import type { ReactNode } from "react";
import { Panel, Switch } from "@/shared/components/ui";

export function SettingsSection({
  title,
  actions,
  children,
}: {
  title: string;
  actions?: ReactNode;
  children: ReactNode;
}) {
  return (
    <Panel className="p-5 gap-3.5">
      {actions ? (
        <div className="flex items-center justify-between gap-2">
          <h3 className="text-[15px] font-bold tracking-tight m-0">{title}</h3>
          {actions}
        </div>
      ) : (
        <h3 className="text-[15px] font-bold tracking-tight m-0">{title}</h3>
      )}
      {children}
    </Panel>
  );
}

export function SettingSwitchRow({
  label,
  checked,
  onChange,
}: {
  label: string;
  checked: boolean;
  onChange: (val: boolean) => void;
}) {
  return (
    <label className="flex items-center justify-between gap-3 px-3 -mx-3 min-h-[44px] sm:min-h-[40px] rounded-[var(--radius-sm)] hover:bg-[var(--bg-inset)]/75 transition-colors cursor-pointer select-none">
      <span className="text-[13.5px] text-[var(--text-primary)]">{label}</span>
      <Switch checked={checked} onCheckedChange={onChange} aria-label={label} />
    </label>
  );
}

export function SettingFieldRow({
  label,
  children,
}: {
  label: string;
  children: ReactNode;
}) {
  return (
    <label className="flex flex-col gap-1.5 text-[12px] font-semibold text-[var(--text-secondary)]">
      <span>{label}</span>
      {children}
    </label>
  );
}
