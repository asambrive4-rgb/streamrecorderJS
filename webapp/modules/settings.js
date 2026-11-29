/* ==========================================================================
   TAB 4: Settings & Safe Shutdown
   ========================================================================== */

import { state, $, esc, showToast, api, applyTheme } from "./core.js";
import { renderHeroRecorder } from "./live.js";
import { renderDiskStatus, renderVodQueue } from "./vod.js";
import {
  renderPatreonDisk,
  triggerPatreonLogin,
  triggerPatreonVerify,
  triggerPatreonLogout,
  savePatreonManualCookie,
} from "./patreon.js";

let lastSettingsSig = "";

function computeSettingsSig(d) {
  return JSON.stringify({
    config: d?.config || {},
    disk: d?.disk || null,
    patreon_disk: d?.patreon_disk || d?.disk || null,
  });
}

export function markSettingsApplied(d) {
  lastSettingsSig = computeSettingsSig(d);
}

export function applySettingsUpdate(d) {
  const sig = computeSettingsSig(d);
  if (sig === lastSettingsSig) return false;
  lastSettingsSig = sig;

  state.config = d.config || state.config;
  state.disk = d.disk || state.disk;
  state.patreonDisk = d.patreon_disk || state.disk;

  applyTheme(state.config.theme_mode);
  renderSettingsForm();
  renderHeroRecorder();
  renderDiskStatus();
  renderPatreonDisk();
  renderVodQueue();
  return true;
}

export function renderSettingsForm() {
  const c = state.config || {};
  $("#setOutputDir").value = c.output_dir || "";
  $("#setUseSubfolder").checked = Boolean(c.use_streamer_subfolder ?? true);
  $("#setQuality").value = c.quality || "best";
  $("#setSegDuration").value = c.segment_duration || "01:00:00";
  $("#setUseProxy").checked = Boolean(c.use_adblock_proxy ?? true);
  $("#setProxyUrls").value = c.proxy_urls || "";
  $("#setAutoConvert").checked = Boolean(c.auto_convert_mp4 ?? true);
  $("#setDeleteOriginal").checked = Boolean(c.converter_delete_original ?? false);
  $("#setVodConcurrent").value = String(c.vod_max_concurrent || 1);
  $("#setVodAutoUnmute").checked = Boolean(c.vod_auto_unmute ?? true);
  if ($("#setVodAutoEnqueue")) $("#setVodAutoEnqueue").checked = Boolean(c.vod_auto_enqueue ?? true);
  $("#setThemeMode").value = c.theme_mode || "Dark";

  if ($("#setWatchlistAutoAdd")) $("#setWatchlistAutoAdd").checked = Boolean(c.watchlist_auto_add_on_paste ?? true);
  if ($("#setPatreonOutputDir")) $("#setPatreonOutputDir").value = c.patreon_output_dir || "";
  if ($("#setPatreonAutoEnqueue")) $("#setPatreonAutoEnqueue").checked = Boolean(c.patreon_auto_enqueue ?? true);
  if ($("#setPatreonSkipDup")) $("#setPatreonSkipDup").checked = Boolean(c.patreon_skip_duplicates ?? true);
  if ($("#setPatreonEmbeds")) $("#setPatreonEmbeds").checked = Boolean(c.patreon_include_embeds ?? true);
  if ($("#setPatreonConcurrentFrags")) $("#setPatreonConcurrentFrags").value = String(c.patreon_concurrent_fragments || 8);

  const t = state.tools || {};
  const d = state.disk || {};
  const rows = [
    ["Streamlink", t.streamlink ? "정상" : "미감지", t.streamlink || "-", Boolean(t.streamlink)],
    ["FFmpeg", t.ffmpeg ? "정상" : "미감지", t.ffmpeg || "-", Boolean(t.ffmpeg)],
    ["yt-dlp (Patreon)", t.yt_dlp ? "정상" : "미감지", t.yt_dlp || "-", Boolean(t.yt_dlp)],
    ["저장 드라이브", `${d.drive || ""} 여유 ${Number(d.free_gb || 0).toFixed(1)} GB`, d.path || "", Number(d.free_gb || 0) >= 20],
  ];
  $("#systemDiagList").innerHTML = rows
    .map(
      ([name, st, path, ok]) => `
      <div class="diag-item">
        <div><strong>${esc(name)}</strong> <span class="status-pill ${ok ? "green" : "amber"}" style="margin-left:5px">${esc(st)}</span></div>
        <span class="diag-path mono" title="${esc(path)}">${esc(path)}</span>
      </div>`
    )
    .join("");
}

export async function saveSettings() {
  const payload = {
    output_dir: $("#setOutputDir").value.trim(),
    use_streamer_subfolder: $("#setUseSubfolder").checked,
    quality: $("#setQuality").value.trim() || "best",
    segment_duration: $("#setSegDuration").value.trim() || "01:00:00",
    use_adblock_proxy: $("#setUseProxy").checked,
    proxy_urls: $("#setProxyUrls").value.trim(),
    auto_convert_mp4: $("#setAutoConvert").checked,
    converter_delete_original: $("#setDeleteOriginal").checked,
    vod_max_concurrent: Number($("#setVodConcurrent").value) || 1,
    vod_auto_unmute: $("#setVodAutoUnmute").checked,
    vod_auto_enqueue: $("#setVodAutoEnqueue") ? $("#setVodAutoEnqueue").checked : true,
    watchlist_auto_add_on_paste: $("#setWatchlistAutoAdd") ? $("#setWatchlistAutoAdd").checked : true,
    patreon_output_dir: $("#setPatreonOutputDir") ? $("#setPatreonOutputDir").value.trim() : "",
    patreon_auto_enqueue: $("#setPatreonAutoEnqueue") ? $("#setPatreonAutoEnqueue").checked : true,
    patreon_skip_duplicates: $("#setPatreonSkipDup") ? $("#setPatreonSkipDup").checked : true,
    patreon_include_embeds: $("#setPatreonEmbeds") ? $("#setPatreonEmbeds").checked : true,
    patreon_concurrent_fragments: $("#setPatreonConcurrentFrags") ? Number($("#setPatreonConcurrentFrags").value) || 8 : 8,
    theme_mode: $("#setThemeMode").value,
  };
  try {
    const res = await api("/api/settings", { method: "POST", body: JSON.stringify(payload) });
    applySettingsUpdate(res);
    showToast("설정이 저장되었습니다.");
  } catch (e) {
    showToast(e.message, "err");
  }
}

export async function triggerSafeShutdown({ onShutdownConfirmed } = {}) {
  const recCnt = (state.recordings || []).length;
  const doShutdown = async (force) => {
    const res = await api("/api/system/shutdown", {
      method: "POST",
      body: JSON.stringify({ force, auto_stop_recordings: true }),
    });
    if (onShutdownConfirmed) onShutdownConfirmed();
    showToast(
      res.message ||
        (recCnt > 0
          ? `라이브 녹화 ${recCnt}건을 자동 중지·저장하고 서버를 종료합니다.`
          : "통합 서버를 안전하게 종료합니다."),
      "warn"
    );
  };
  try {
    await doShutdown(false);
  } catch (err) {
    if (err.status === 409) {
      if (confirm(`${err.message}\n\n진행 중인 작업을 안전하게 중단하고 통합 서버를 종료할까요?`)) {
        try {
          await doShutdown(true);
        } catch (err2) {
          showToast(err2.message || "강제 종료 요청에 실패했습니다.", "err");
        }
      }
    } else {
      showToast(err.message, "err");
    }
  }
}

function pollHealthAndReload() {
  const startedAt = Date.now();
  const maxWaitMs = 20000;
  setTimeout(async function check() {
    if (Date.now() - startedAt > maxWaitMs) {
      showToast("재시작 확인 시간이 초과되었습니다. 페이지를 새로고침해 주세요.", "warn");
      return;
    }
    try {
      const resp = await fetch("/api/health", { cache: "no-store" });
      if (resp.ok) {
        window.location.reload();
        return;
      }
    } catch {}
    setTimeout(check, 600);
  }, 1000);
}

export async function triggerSafeRestart({ onRestartConfirmed } = {}) {
  const recCnt = (state.recordings || []).length;
  const promptMsg =
    recCnt > 0
      ? `현재 라이브 녹화 ${recCnt}건이 진행 중입니다.\n녹화를 자동 중지·저장한 뒤 서버를 재시작하고, 재시작 후 녹화를 이어서 시작할까요?`
      : "통합 서버를 재시작할까요?\n잠시 후 자동으로 다시 연결됩니다.";
  if (!confirm(promptMsg)) return;

  const doRestart = async (force) => {
    const res = await api("/api/system/restart", {
      method: "POST",
      body: JSON.stringify({ force, auto_stop_recordings: true, resume_recordings: true }),
    });
    if (onRestartConfirmed) onRestartConfirmed();
    showToast(
      res.message || "통합 서버를 재시작하는 중입니다... 잠시 후 자동 새로고침됩니다.",
      "warn"
    );
    pollHealthAndReload();
  };
  try {
    await doRestart(false);
  } catch (err) {
    if (err.status === 409) {
      if (confirm(`${err.message}\n\n진행 중인 다운로드/변환 작업도 중단하고 통합 서버를 재시작할까요?`)) {
        try {
          await doRestart(true);
        } catch (err2) {
          showToast(err2.message || "재시작 요청에 실패했습니다.", "err");
        }
      }
    } else {
      showToast(err.message, "err");
    }
  }
}

export function bindSettingsEvents() {
  $("#btnBrowseDir").addEventListener("click", async () => {
    try {
      const res = await api("/api/settings/browse-folder", { method: "POST" });
      if (res.selected && res.output_dir) {
        $("#setOutputDir").value = res.output_dir;
        showToast("저장 폴더를 변경했습니다.");
      }
    } catch (e) {
      showToast(e.message, "err");
    }
  });
  $("#btnSettingsOpenDir").addEventListener("click", () =>
    api("/api/files/open-folder", { method: "POST", body: JSON.stringify({ streamer_id: "all" }) }).catch((e) => showToast(e.message, "err"))
  );
  $("#btnSaveSettings").addEventListener("click", saveSettings);

  $("#btnSetPatreonLogin").addEventListener("click", triggerPatreonLogin);
  $("#btnSetPatreonVerify").addEventListener("click", triggerPatreonVerify);
  $("#btnSetPatreonLogout").addEventListener("click", triggerPatreonLogout);
  $("#btnSetPatreonSaveCookie").addEventListener("click", savePatreonManualCookie);
  $("#btnBrowsePatreonDir").addEventListener("click", async () => {
    try {
      const res = await api("/api/settings/browse-patreon-folder", { method: "POST" });
      if (res.selected && res.patreon_output_dir) {
        $("#setPatreonOutputDir").value = res.patreon_output_dir;
        showToast("Patreon 저장 경로를 변경했습니다.");
      }
    } catch (e) {
      showToast(e.message, "err");
    }
  });
  $("#btnResetPatreonDir").addEventListener("click", async () => {
    try {
      const res = await api("/api/settings", { method: "POST", body: JSON.stringify({ patreon_output_dir: "" }) });
      applySettingsUpdate(res);
      showToast("Patreon 저장 경로를 기본 recordings 폴더 공유로 되돌렸습니다.");
    } catch (e) {
      showToast(e.message, "err");
    }
  });
}
