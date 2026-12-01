import { useState } from "react";
import { Copy, FolderOpen, RotateCcw, Save } from "lucide-react";
import { apiRequest } from "@/shared/api/client";
import { Badge, Switch } from "@/shared/components/ui/Primitives";
import { Button } from "@/shared/components/ui/Button";
import { useToast } from "@/shared/components/ui/ToastProvider";
import type { ThemeMode } from "@/shared/hooks/useTheme";
import { copyTextWithFallback } from "@/shared/utils/format";
import type { UnifiedState } from "@/webapp/types";

export function SettingsTab(props: {
  state: UnifiedState;
  onThemeModeChange: (mode: ThemeMode) => void;
  onSafeRestart: () => void;
  onSafeShutdown: () => void;
  onRefreshState: () => void;
}) {
  const cfgSig = JSON.stringify(props.state.config || {});
  return <SettingsForm key={cfgSig} {...props} />;
}

function SettingsForm({
  state,
  onThemeModeChange,
  onSafeRestart,
  onSafeShutdown,
  onRefreshState,
}: {
  state: UnifiedState;
  onThemeModeChange: (mode: ThemeMode) => void;
  onSafeRestart: () => void;
  onSafeShutdown: () => void;
  onRefreshState: () => void;
}) {
  const { showToast } = useToast();
  const cfg = state.config || {};

  const [form, setForm] = useState({
    output_dir: String(cfg.output_dir || ""),
    use_streamer_subfolder: Boolean(cfg.use_streamer_subfolder ?? true),
    quality: String(cfg.quality || "best"),
    segment_duration: String(cfg.segment_duration || "01:00:00"),
    use_adblock_proxy: Boolean(cfg.use_adblock_proxy ?? true),
    proxy_urls: String(cfg.proxy_urls || ""),
    auto_convert_mp4: Boolean(cfg.auto_convert_mp4 ?? true),
    converter_delete_original: Boolean(cfg.converter_delete_original ?? false),
    vod_max_concurrent: Number(cfg.vod_max_concurrent ?? 1),
    vod_auto_unmute: Boolean(cfg.vod_auto_unmute ?? true),
    vod_auto_enqueue: Boolean(cfg.vod_auto_enqueue ?? true),
    theme_mode: String(cfg.theme_mode || "Dark") as ThemeMode,
    watchlist_auto_add_on_paste: Boolean(cfg.watchlist_auto_add_on_paste ?? true),
    patreon_output_dir: String(cfg.patreon_output_dir || ""),
    patreon_auto_enqueue: Boolean(cfg.patreon_auto_enqueue ?? true),
    patreon_skip_duplicates: Boolean(cfg.patreon_skip_duplicates ?? true),
    patreon_include_embeds: Boolean(cfg.patreon_include_embeds ?? true),
    patreon_concurrent_fragments: Number(cfg.patreon_concurrent_fragments ?? 8),
  });

  const [cookieInput, setCookieInput] = useState("");
  const [saving, setSaving] = useState(false);

  const handleSave = async () => {
    setSaving(true);
    try {
      await apiRequest("/api/settings", { method: "POST", body: form });
      onThemeModeChange(form.theme_mode);
      showToast("설정을 저장했습니다.", "ok");
      onRefreshState();
    } catch (err: any) {
      showToast(err?.message || "설정 저장 실패", "err");
    } finally {
      setSaving(false);
    }
  };

  const handleBrowseFolder = async (kind: "main" | "patreon") => {
    try {
      const endpoint =
        kind === "patreon"
          ? "/api/settings/browse-patreon-folder"
          : "/api/settings/browse-folder";
      const res = await apiRequest<{ selected: boolean; output_dir?: string; patreon_output_dir?: string }>(
        endpoint,
        { method: "POST" },
      );
      if (res.selected) {
        if (kind === "patreon" && res.patreon_output_dir !== undefined) {
          setForm((p) => ({ ...p, patreon_output_dir: res.patreon_output_dir || "" }));
        } else if (res.output_dir) {
          setForm((p) => ({ ...p, output_dir: res.output_dir || p.output_dir }));
        }
        showToast("저장 폴더를 변경했습니다.", "ok");
        onRefreshState();
      }
    } catch (err: any) {
      showToast(err?.message || "폴더 선택 실패", "err");
    }
  };

  const ms = state.media_server;
  const auth = state.patreon_auth;
  const disk = state.disk;
  const freeGb = Number(disk?.free_gb ?? 0);

  return (
    <div className="max-w-[700px] mx-auto flex flex-col gap-3.5 pb-10">
      {/* Sticky Top Save Bar */}
      <div className="sticky top-[56px] z-20 flex items-center justify-between gap-2 px-3.5 py-2.5 rounded-[var(--radius-lg)] border border-[var(--border-strong)] bg-[var(--bg-surface)] shadow-[var(--shadow-subtle)]">
        <span className="text-[13px] font-bold">환경 설정</span>
        <Button size="sm" variant="primary" disabled={saving} onClick={() => void handleSave()}>
          <Save className="w-3.5 h-3.5" />
          {saving ? "저장 중..." : "변경사항 저장"}
        </Button>
      </div>

      {/* Section 1: Storage & Live Recording */}
      <section className="rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-surface)] p-4 flex flex-col gap-3">
        <h3 className="text-[14px] font-bold m-0">1. 저장 경로 · 라이브 녹화</h3>

        <div className="flex flex-col gap-1.5">
          <span className="text-[12px] font-semibold text-[var(--text-secondary)]">기본 저장 폴더</span>
          <div className="flex flex-wrap gap-1.5">
            <input
              type="text"
              value={form.output_dir}
              onChange={(e) => setForm((p) => ({ ...p, output_dir: e.target.value }))}
              className="flex-1 min-w-[200px] h-9 px-3 rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-inset)] mono text-[12px]"
            />
            <Button size="sm" variant="secondary" className="h-9" onClick={() => void handleBrowseFolder("main")}>
              찾아보기
            </Button>
            <Button
              size="sm"
              variant="ghost"
              className="h-9"
              onClick={() => void apiRequest("/api/files/open-folder", { method: "POST", body: {} })}
            >
              <FolderOpen className="w-3.5 h-3.5" />
              열기
            </Button>
          </div>
        </div>

        <SettingSwitchRow
          label="스트리머별 하위 폴더 자동 생성"
          checked={form.use_streamer_subfolder}
          onChange={(v) => setForm((p) => ({ ...p, use_streamer_subfolder: v }))}
        />

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
          <label className="flex flex-col gap-1 text-[12px] font-semibold text-[var(--text-secondary)]">
            <span>녹화 화질</span>
            <input
              type="text"
              list="dlQualityOpts"
              value={form.quality}
              onChange={(e) => setForm((p) => ({ ...p, quality: e.target.value }))}
              className="h-9 px-3 rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-inset)] text-[13px]"
            />
            <datalist id="dlQualityOpts">
              <option value="best" />
              <option value="1080p60,1080p,best" />
              <option value="720p60,720p,best" />
              <option value="audio_only" />
            </datalist>
          </label>
          <label className="flex flex-col gap-1 text-[12px] font-semibold text-[var(--text-secondary)]">
            <span>세그먼트 분할 주기</span>
            <input
              type="text"
              list="dlSegOpts"
              value={form.segment_duration}
              onChange={(e) => setForm((p) => ({ ...p, segment_duration: e.target.value }))}
              className="h-9 px-3 rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-inset)] mono text-[13px]"
            />
            <datalist id="dlSegOpts">
              <option value="00:30:00" />
              <option value="01:00:00" />
              <option value="02:00:00" />
            </datalist>
          </label>
        </div>

        <SettingSwitchRow
          label="트위치 광고 차단 프록시 사용 (ttvlol)"
          checked={form.use_adblock_proxy}
          onChange={(v) => setForm((p) => ({ ...p, use_adblock_proxy: v }))}
        />

        <label className="flex flex-col gap-1 text-[12px] font-semibold text-[var(--text-secondary)]">
          <span>프록시 URL (쉼표 구분)</span>
          <input
            type="text"
            value={form.proxy_urls}
            onChange={(e) => setForm((p) => ({ ...p, proxy_urls: e.target.value }))}
            className="h-9 px-3 rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-inset)] mono text-[12px]"
          />
        </label>
      </section>

      {/* Section 2: MP4 Conversion, VOD & Theme */}
      <section className="rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-surface)] p-4 flex flex-col gap-3">
        <h3 className="text-[14px] font-bold m-0">2. MP4 변환 · VOD 복구 · 테마</h3>

        <SettingSwitchRow
          label="녹화 세그먼트 완료 시 자동 MP4 변환"
          checked={form.auto_convert_mp4}
          onChange={(v) => setForm((p) => ({ ...p, auto_convert_mp4: v }))}
        />
        <SettingSwitchRow
          label="MP4 변환 완료 후 원본 .ts 삭제"
          checked={form.converter_delete_original}
          onChange={(v) => setForm((p) => ({ ...p, converter_delete_original: v }))}
        />
        <SettingSwitchRow
          label="VOD 음소거 구간 자동 복구 (-unmuted 우선 탐색)"
          checked={form.vod_auto_unmute}
          onChange={(v) => setForm((p) => ({ ...p, vod_auto_unmute: v }))}
        />
        <SettingSwitchRow
          label="SullyGnome 링크 분석 시 자동 다운로드 대기열 등록"
          checked={form.vod_auto_enqueue}
          onChange={(v) => setForm((p) => ({ ...p, vod_auto_enqueue: v }))}
        />

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
          <label className="flex flex-col gap-1 text-[12px] font-semibold text-[var(--text-secondary)]">
            <span>VOD 동시 다운로드 수</span>
            <select
              value={form.vod_max_concurrent}
              onChange={(e) => setForm((p) => ({ ...p, vod_max_concurrent: Number(e.target.value) }))}
              className="h-9 px-2.5 rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-inset)] text-[13px]"
            >
              <option value={1}>1개 (안정 권장)</option>
              <option value={2}>2개</option>
            </select>
          </label>
          <label className="flex flex-col gap-1 text-[12px] font-semibold text-[var(--text-secondary)]">
            <span>테마 모드</span>
            <select
              value={form.theme_mode}
              onChange={(e) => setForm((p) => ({ ...p, theme_mode: e.target.value as ThemeMode }))}
              className="h-9 px-2.5 rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-inset)] text-[13px]"
            >
              <option value="Dark">다크 (Dark)</option>
              <option value="Light">라이트 (Light)</option>
              <option value="System">시스템 설정 따름 (System)</option>
            </select>
          </label>
        </div>
      </section>

      {/* Section 3: Media Server & Addresses */}
      <section className="rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-surface)] p-4 flex flex-col gap-3">
        <div className="flex items-center justify-between gap-2">
          <h3 className="text-[14px] font-bold m-0">3. 서버 영상 보관함 · 접속 주소</h3>
          <div className="flex items-center gap-2">
            <Badge tone={ms.running ? "green" : "muted"}>
              {ms.running ? `실행 중 (:${ms.port})` : "중지됨"}
            </Badge>
            <Button
              size="xs"
              variant={ms.running ? "secondary" : "primary"}
              onClick={() =>
                void apiRequest(
                  ms.running ? "/api/media-server/stop" : "/api/media-server/start",
                  { method: "POST" },
                ).then(() => onRefreshState())
              }
            >
              {ms.running ? "중지" : "시작"}
            </Button>
          </div>
        </div>

        <SettingSwitchRow
          label="통합 앱 실행 시 영상 보관함 서버 자동 시작"
          checked={Boolean(ms.autostart)}
          onChange={(enabled) =>
            void apiRequest("/api/media-server/autostart", {
              method: "POST",
              body: { enabled },
            }).then(() => onRefreshState())
          }
        />

        <SettingSwitchRow
          label="볼 영상 탭에서 링크 붙여넣기 시 즉시 자동 추가"
          checked={form.watchlist_auto_add_on_paste}
          onChange={(v) => setForm((p) => ({ ...p, watchlist_auto_add_on_paste: v }))}
        />

        <div className="flex flex-col gap-1.5">
          {[
            { label: "통합 레코더 (PC)", url: state.recorder_server?.url || window.location.origin },
            { label: "영상 보관함 (핫스팟)", url: ms.hotspot_url },
            { label: "영상 보관함 (PC)", url: ms.pc_url },
          ].map((row) => (
            <div
              key={row.label}
              className="flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-[var(--radius-sm)] bg-[var(--bg-inset)] border border-[var(--border)] text-[12px]"
            >
              <span className="text-[var(--text-secondary)] shrink-0">{row.label}</span>
              <code className="mono text-[11.5px] truncate ml-auto">{row.url}</code>
              <Button
                size="xs"
                variant="ghost"
                onClick={() =>
                  void copyTextWithFallback(row.url).then((ok) =>
                    showToast(ok ? "주소 복사됨" : "복사 실패", ok ? "ok" : "warn"),
                  )
                }
              >
                <Copy className="w-3 h-3" />
              </Button>
            </div>
          ))}
        </div>
      </section>

      {/* Section 4: Patreon Downloader */}
      <section className="rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-surface)] p-4 flex flex-col gap-3">
        <div className="flex items-center justify-between gap-2">
          <h3 className="text-[14px] font-bold m-0">4. Patreon 다운로더</h3>
          <Badge tone={auth?.authenticated ? "green" : "amber"}>
            {auth?.authenticated ? `${auth.user_name || "연동됨"}` : "미인증"}
          </Badge>
        </div>

        <div className="flex flex-col gap-1.5">
          <span className="text-[12px] font-semibold text-[var(--text-secondary)]">
            Patreon 저장 폴더 (비워두면 기본 저장 폴더 사용)
          </span>
          <div className="flex flex-wrap gap-1.5">
            <input
              type="text"
              value={form.patreon_output_dir}
              onChange={(e) => setForm((p) => ({ ...p, patreon_output_dir: e.target.value }))}
              placeholder="기본 저장 폴더와 동일"
              className="flex-1 min-w-[180px] h-9 px-3 rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-inset)] mono text-[12px]"
            />
            <Button size="sm" variant="secondary" className="h-9" onClick={() => void handleBrowseFolder("patreon")}>
              찾아보기
            </Button>
            <Button
              size="sm"
              variant="ghost"
              className="h-9"
              onClick={() => {
                setForm((p) => ({ ...p, patreon_output_dir: "" }));
                void apiRequest("/api/settings", {
                  method: "POST",
                  body: { patreon_output_dir: "" },
                }).then(() => {
                  showToast("Patreon 저장 폴더를 기본값으로 되돌렸습니다.", "ok");
                  onRefreshState();
                });
              }}
            >
              기본값
            </Button>
          </div>
        </div>

        <SettingSwitchRow
          label="Patreon URL 붙여넣기 시 자동 대기열 추가"
          checked={form.patreon_auto_enqueue}
          onChange={(v) => setForm((p) => ({ ...p, patreon_auto_enqueue: v }))}
        />
        <SettingSwitchRow
          label="이미 받은 영상 건너뛰기 (.patreon_archive)"
          checked={form.patreon_skip_duplicates}
          onChange={(v) => setForm((p) => ({ ...p, patreon_skip_duplicates: v }))}
        />
        <SettingSwitchRow
          label="임베드(외부) 영상 포함 다운로드"
          checked={form.patreon_include_embeds}
          onChange={(v) => setForm((p) => ({ ...p, patreon_include_embeds: v }))}
        />

        <label className="flex flex-col gap-1 text-[12px] font-semibold text-[var(--text-secondary)]">
          <span>동시 조각(Fragment) 다운로드 수</span>
          <select
            value={form.patreon_concurrent_fragments}
            onChange={(e) =>
              setForm((p) => ({ ...p, patreon_concurrent_fragments: Number(e.target.value) }))
            }
            className="h-9 px-2.5 rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-inset)] text-[13px] max-w-[180px]"
          >
            {[4, 8, 12, 16].map((n) => (
              <option key={n} value={n}>
                {n}개
              </option>
            ))}
          </select>
        </label>

        <div className="flex flex-wrap items-center gap-2">
          <Button
            size="sm"
            variant="secondary"
            onClick={() =>
              void apiRequest("/api/patreon/auth/login", { method: "POST" }).then(() =>
                onRefreshState(),
              )
            }
          >
            Patreon 로그인
          </Button>
          <Button
            size="sm"
            variant="ghost"
            onClick={() =>
              void apiRequest("/api/patreon/auth/verify", { method: "POST" }).then(() =>
                onRefreshState(),
              )
            }
          >
            상태 확인
          </Button>
          <Button
            size="sm"
            variant="ghost"
            onClick={() =>
              void apiRequest("/api/patreon/auth/logout", { method: "POST" }).then(() => {
                showToast("Patreon 로그아웃 완료", "ok");
                onRefreshState();
              })
            }
          >
            로그아웃
          </Button>
        </div>

        <details className="rounded-[var(--radius-md)] border border-[var(--border)] bg-[var(--bg-inset)] p-2.5">
          <summary className="text-[12px] font-semibold text-[var(--text-secondary)] cursor-pointer">
            수동 쿠키 / cookies.txt 직접 입력
          </summary>
          <div className="mt-2 flex flex-col gap-2">
            <textarea
              rows={3}
              value={cookieInput}
              onChange={(e) => setCookieInput(e.target.value)}
              placeholder="session_id 값 또는 Netscape cookies.txt 내용 붙여넣기"
              className="w-full p-2 rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--bg-surface)] mono text-[11.5px]"
            />
            <Button
              size="xs"
              variant="secondary"
              className="self-end"
              onClick={() =>
                void apiRequest("/api/patreon/auth/cookie", {
                  method: "POST",
                  body: { cookie: cookieInput },
                })
                  .then(() => {
                    setCookieInput("");
                    showToast("수동 쿠키가 적용되었습니다.", "ok");
                    onRefreshState();
                  })
                  .catch((err: any) => showToast(err?.message || "쿠키 적용 실패", "err"))
              }
            >
              쿠키 적용
            </Button>
          </div>
        </details>
      </section>

      {/* Section 5: System Diagnostics & Control */}
      <section className="rounded-[var(--radius-lg)] border border-[var(--border)] bg-[var(--bg-surface)] p-4 flex flex-col gap-3">
        <h3 className="text-[14px] font-bold m-0">5. 시스템 진단 · 서버 제어</h3>

        <div className="flex flex-col gap-1.5 text-[12px]">
          {[
            { name: "Streamlink", path: state.tools?.streamlink },
            { name: "FFmpeg", path: state.tools?.ffmpeg },
            { name: "yt-dlp (Patreon)", path: state.tools?.yt_dlp },
          ].map((tool) => (
            <div
              key={tool.name}
              className="flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-[var(--radius-sm)] bg-[var(--bg-inset)] border border-[var(--border)]"
            >
              <div className="flex items-center gap-2">
                <span className="font-semibold">{tool.name}</span>
                <Badge tone={tool.path ? "green" : "red"}>{tool.path ? "준비됨" : "미감지"}</Badge>
              </div>
              <span className="mono text-[11px] text-[var(--text-tertiary)] truncate max-w-[340px]">
                {tool.path || "경로를 찾지 못했습니다"}
              </span>
            </div>
          ))}

          <div className="flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-[var(--radius-sm)] bg-[var(--bg-inset)] border border-[var(--border)]">
            <div className="flex items-center gap-2">
              <span className="font-semibold">저장 드라이브</span>
              <Badge tone={freeGb >= 20 ? "green" : "amber"}>
                {freeGb >= 20 ? "여유 충분" : "여유 부족"}
              </Badge>
            </div>
            <span className="mono text-[11.5px] tabular">
              남은 공간 {Number.isFinite(freeGb) ? `${freeGb.toFixed(1)} GB` : "-"}
            </span>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-end gap-2 pt-2 border-t border-[var(--border)]">
          <Button size="sm" variant="secondary" onClick={onSafeRestart}>
            <RotateCcw className="w-3.5 h-3.5" />
            통합 서버 재시작
          </Button>
          <Button size="sm" variant="danger" onClick={onSafeShutdown}>
            통합 서버 안전 종료
          </Button>
        </div>
      </section>
    </div>
  );
}

function SettingSwitchRow({
  label,
  checked,
  onChange,
}: {
  label: string;
  checked: boolean;
  onChange: (val: boolean) => void;
}) {
  return (
    <div className="flex items-center justify-between gap-3 py-0.5">
      <span className="text-[13px] text-[var(--text-primary)]">{label}</span>
      <Switch checked={checked} onCheckedChange={onChange} aria-label={label} />
    </div>
  );
}
