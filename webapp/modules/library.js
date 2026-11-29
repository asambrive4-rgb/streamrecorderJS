/* ==========================================================================
   TAB 3: Library & MP4 Converter
   ========================================================================== */

import { state, $, $$, esc, showToast, api, renderGlobalStatus } from "./core.js";
import { renderDiskStatus } from "./vod.js";
import { quickAddToWatchlist } from "./watchlist.js";

let libRefreshTimer = null;
let libraryAbortController = null;
let libSearchDebounceTimer = null;

export async function fetchLibrary() {
  if (libraryAbortController) {
    libraryAbortController.abort();
  }
  const controller = new AbortController();
  libraryAbortController = controller;

  try {
    const data = await api("/api/library", { signal: controller.signal });
    if (libraryAbortController !== controller) return;

    state.library = data.library;
    state.converter = data.converter;
    state.disk = data.disk;

    const validConvertPaths = new Set(
      ((data.library && data.library.files) || [])
        .filter((f) => f.can_convert)
        .map((f) => f.rel_path)
    );
    for (const p of Array.from(state.libSelectedPaths)) {
      if (!validConvertPaths.has(p)) state.libSelectedPaths.delete(p);
    }

    renderLibrary();
    renderConverterProgress();
    renderDiskStatus();
    renderGlobalStatus();
  } catch (e) {
    if (e.name === "AbortError") return;
    showToast(e.message, "err");
  } finally {
    if (libraryAbortController === controller) {
      libraryAbortController = null;
    }
  }
}

export function scheduleLibraryRefresh() {
  if (libRefreshTimer) clearTimeout(libRefreshTimer);
  libRefreshTimer = setTimeout(() => {
    if (state.activeTab === "library") fetchLibrary();
  }, 350);
}

export function renderConverterProgress() {
  const c = state.converter || {};
  const card = $("#convertProgressCard");
  if (!c.is_converting) {
    card.classList.add("hidden");
    return;
  }
  card.classList.remove("hidden");
  $("#convCurrentFile").textContent = c.current_file || "준비 중...";
  $("#convSpeed").textContent = c.speed ? `속도 ${c.speed}` : "";
  $("#convProgressBar").style.width = `${Math.min(100, Math.max(0, Number(c.progress || 0)))}%`;
  $("#convProgressText").textContent = c.progress_text || "변환 중...";
  $("#convQueueCounter").textContent = `${c.queue_done || 0} / ${c.queue_total || 0}`;
}

export function renderLibraryChips() {
  const lib = state.library;
  if (!lib) return;

  $("#librarySummarySub").textContent =
    `총 ${lib.total_files}개 (${lib.total_size_label}) · MP4 ${lib.mp4_count} · 미변환 TS ${lib.unconverted_ts_count}`;

  const chipsEl = $("#libStreamerChips");
  chipsEl.innerHTML = [
    `<button class="chip ${state.libStreamerFilter === "all" ? "active" : ""}" data-lib-sid="all" type="button">전체 <span class="chip-count">${lib.total_files}</span></button>`,
    ...(lib.streamers || []).map(
      (s) => `<button class="chip ${state.libStreamerFilter === s.id ? "active" : ""}" data-lib-sid="${esc(s.id)}" type="button">${esc(s.name)} <span class="chip-count">${s.count}</span></button>`
    ),
  ].join("");
}

export function syncSelectAllCheckbox() {
  const chkAll = $("#chkSelectAllFiles");
  if (!chkAll) return;
  const boxes = $$("#libTableBody [data-chk-file]");
  chkAll.checked = boxes.length > 0 && boxes.every((chk) => chk.checked);
}

export function renderLibraryTable() {
  const lib = state.library;
  if (!lib) return;

  const q = (state.libSearch || "").trim().toLowerCase();
  const filtered = (lib.files || []).filter((f) => {
    if (state.libStreamerFilter !== "all" && f.streamer_id !== state.libStreamerFilter) return false;
    if (state.libTypeFilter === "pending_ts" && !(f.ext === "ts" && !f.has_mp4)) return false;
    if (state.libTypeFilter === "mp4" && f.ext !== "mp4") return false;
    if (q && !f.filename.toLowerCase().includes(q) && !f.streamer_name.toLowerCase().includes(q)) return false;
    return true;
  });

  const tbody = $("#libTableBody");
  const emptyEl = $("#libEmptyState");
  if (!filtered.length) {
    tbody.innerHTML = "";
    emptyEl.classList.remove("hidden");
    updateSelectedConvertBtn();
    syncSelectAllCheckbox();
    return;
  }
  emptyEl.classList.add("hidden");

  tbody.innerHTML = filtered
    .map((f) => {
      let badge = `<span class="status-pill blue">MP4</span>`;
      if (f.is_recording) badge = `<span class="status-pill red">● 녹화 중</span>`;
      else if (f.ext === "ts" && !f.has_mp4) badge = `<span class="status-pill amber">미변환 TS</span>`;
      else if (f.ext === "ts" && f.has_mp4) badge = `<span class="status-pill gray">원본 TS</span>`;
      else if (f.kind === "vod") badge = `<span class="status-pill green">VOD</span>`;

      const checked = state.libSelectedPaths.has(f.rel_path) ? "checked" : "";
      const convBtn = f.can_convert
        ? `<button class="btn btn-secondary btn-xs" data-conv-one="${esc(f.rel_path)}" type="button">${f.has_mp4 ? "재변환" : "변환"}</button>`
        : "";

      return `
        <tr>
          <td class="col-chk">${f.can_convert ? `<input type="checkbox" data-chk-file="${esc(f.rel_path)}" ${checked} />` : ""}</td>
          <td class="col-badge">${badge}</td>
          <td class="file-name-cell" title="${esc(f.filename)}">
            <span class="file-name-text">${esc(f.filename)}</span>
            <span class="file-streamer-tag">${esc(f.streamer_name)} · ${esc(f.date_label)}</span>
          </td>
          <td class="col-size mono">${esc(f.size_label)}</td>
          <td class="col-actions">
            <div class="lib-row-actions">
              ${convBtn}
              <button class="wl-icon-btn" data-add-wl="${esc(f.rel_path)}" type="button" title="볼 영상 목록에 추가">+ 볼 영상</button>
              <button class="wl-icon-btn" data-open-ext="${esc(f.rel_path)}" type="button">열기</button>
              <button class="wl-icon-btn" data-open-dir="${esc(f.rel_path)}" type="button">폴더</button>
            </div>
          </td>
        </tr>`;
    })
    .join("");

  updateSelectedConvertBtn();
  syncSelectAllCheckbox();
}

export function renderLibrary() {
  if (!state.library) return;
  renderLibraryChips();
  renderLibraryTable();
}

export function updateSelectedConvertBtn() {
  const cnt = state.libSelectedPaths.size;
  const btn = $("#btnConvertSelected");
  btn.textContent = `선택 변환 (${cnt})`;
  btn.disabled = cnt === 0;
}

export function bindLibraryEvents() {
  // Event delegation on #libStreamerChips
  $("#libStreamerChips").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-lib-sid]");
    if (!btn) return;
    state.libStreamerFilter = btn.dataset.libSid;
    state.libSelectedPaths.clear();
    $$("#libStreamerChips [data-lib-sid]").forEach((el) => {
      el.classList.toggle("active", el.dataset.libSid === state.libStreamerFilter);
    });
    renderLibraryTable();
  });

  // Event delegation on #libTableBody
  const tbody = $("#libTableBody");
  tbody.addEventListener("change", (e) => {
    const chk = e.target.closest("[data-chk-file]");
    if (!chk) return;
    if (chk.checked) state.libSelectedPaths.add(chk.dataset.chkFile);
    else state.libSelectedPaths.delete(chk.dataset.chkFile);
    updateSelectedConvertBtn();
    syncSelectAllCheckbox();
  });

  tbody.addEventListener("click", async (e) => {
    const convBtn = e.target.closest("[data-conv-one]");
    if (convBtn) {
      try {
        const res = await api("/api/convert", {
          method: "POST",
          body: JSON.stringify({ mode: "selected", rel_paths: [convBtn.dataset.convOne], force_overwrite: true }),
        });
        showToast(res.message);
      } catch (err) {
        showToast(err.message, "err");
      }
      return;
    }

    const openExtBtn = e.target.closest("[data-open-ext]");
    if (openExtBtn) {
      api("/api/files/open-external", {
        method: "POST",
        body: JSON.stringify({ rel_path: openExtBtn.dataset.openExt }),
      }).catch((err) => showToast(err.message, "err"));
      return;
    }

    const addWlBtn = e.target.closest("[data-add-wl]");
    if (addWlBtn) {
      const rel = addWlBtn.dataset.addWl;
      const f = (state.library?.files || []).find((x) => x.rel_path === rel);
      if (f) {
        quickAddToWatchlist({
          url: f.rel_path,
          title: f.filename.replace(/\.[^.]+$/, ""),
          channel: f.streamer_name || f.streamer_id || "",
          platform: "streamrecorderJS",
        });
      }
      return;
    }

    const openDirBtn = e.target.closest("[data-open-dir]");
    if (openDirBtn) {
      api("/api/files/open-folder", {
        method: "POST",
        body: JSON.stringify({ rel_path: openDirBtn.dataset.openDir }),
      }).catch((err) => showToast(err.message, "err"));
    }
  });

  $$("#libTypeFilter .seg-btn").forEach((btn) =>
    btn.addEventListener("click", () => {
      $$("#libTypeFilter .seg-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.libTypeFilter = btn.dataset.filter;
      renderLibraryTable();
    })
  );

  $("#libSearchInput").addEventListener("input", (e) => {
    const val = e.target.value;
    if (libSearchDebounceTimer) clearTimeout(libSearchDebounceTimer);
    libSearchDebounceTimer = setTimeout(() => {
      state.libSearch = val;
      renderLibraryTable();
    }, 150);
  });

  $("#chkSelectAllFiles").addEventListener("change", (e) => {
    state.libSelectedPaths.clear();
    if (e.target.checked) {
      $$("#libTableBody [data-chk-file]").forEach((chk) => {
        chk.checked = true;
        state.libSelectedPaths.add(chk.dataset.chkFile);
      });
    } else {
      $$("#libTableBody [data-chk-file]").forEach((chk) => { chk.checked = false; });
    }
    updateSelectedConvertBtn();
  });

  $("#btnConvertSelected").addEventListener("click", async () => {
    const paths = Array.from(state.libSelectedPaths);
    if (!paths.length) return;
    try {
      const res = await api("/api/convert", {
        method: "POST",
        body: JSON.stringify({ mode: "selected", rel_paths: paths, force_overwrite: false }),
      });
      state.libSelectedPaths.clear();
      $("#chkSelectAllFiles").checked = false;
      renderLibraryTable();
      showToast(res.message);
    } catch (e) {
      showToast(e.message, "err");
    }
  });

  $("#btnConvertAll").addEventListener("click", async () => {
    try {
      const res = await api("/api/convert", {
        method: "POST",
        body: JSON.stringify({ mode: "all", streamer_id: state.libStreamerFilter }),
      });
      showToast(res.message, res.added > 0 ? "ok" : "warn");
    } catch (e) {
      showToast(e.message, "err");
    }
  });

  $("#btnCancelConvert").addEventListener("click", async () => {
    try {
      await api("/api/convert/cancel", { method: "POST" });
      showToast("MP4 변환 중지를 요청했습니다.", "warn");
    } catch (e) {
      showToast(e.message || "변환 중지 요청에 실패했습니다.", "err");
    }
  });

  $("#btnLibOpenFolder").addEventListener("click", () =>
    api("/api/files/open-folder", { method: "POST", body: JSON.stringify({ streamer_id: state.libStreamerFilter }) }).catch((e) => showToast(e.message, "err"))
  );
  $("#btnLibRefresh").addEventListener("click", fetchLibrary);
}
