/* ==========================================================================
   TAB 1: Live Recording, Streamer Management, Logs & Active Multi-Rec Strip
   ========================================================================== */

import { PROFILE_COLORS, state, $, $$, esc, showToast, api } from "./core.js";

const LOG_DOM_CAP = 300;

export function getRecordingMap() {
  const map = {};
  for (const s of state.recordings) map[s.streamer_id] = s;
  return map;
}

export function updateStreamerSelectionInPlace(sid) {
  $$("#streamerList .streamer-card[data-sid]").forEach((card) => {
    card.classList.toggle("selected", card.dataset.sid === sid);
  });
}

export function renderStreamers() {
  const listEl = $("#streamerList");
  const recMap = getRecordingMap();
  const liveCount = state.streamers.filter((s) => s.is_live === true).length;
  $("#streamerCountSub").textContent = liveCount > 0 ? `${state.streamers.length} · LIVE ${liveCount}` : String(state.streamers.length);

  if (!state.streamers.length) {
    listEl.innerHTML = `<div class="empty-block"><p class="empty-title">스트리머 없음</p><p class="empty-sub">+ 추가 버튼으로 등록</p></div>`;
    renderHeroRecorder();
    return;
  }

  listEl.innerHTML = state.streamers
    .map((s) => {
      const selected = s.id === state.selectedStreamerId;
      const rec = recMap[s.id];
      const liveBadge = s.is_live === true
        ? `<span class="status-pill red">LIVE</span>`
        : s.is_live === false
        ? `<span class="status-pill gray">OFF</span>`
        : `<span class="status-pill gray">...</span>`;
      const quickCls = rec ? "active" : (s.is_live ? "live-ready" : "");
      const quickTitle = rec ? "녹화 종료" : "원클릭 녹화 시작";
      return `
        <div class="streamer-card ${selected ? "selected" : ""} ${rec ? "is-rec" : ""}" data-sid="${esc(s.id)}">
          <img class="avatar-sm" src="${esc(s.avatar_url)}" alt="" loading="lazy" />
          <div class="streamer-info">
            <div class="streamer-name-row">
              <span class="streamer-name">${esc(s.name)}</span>
              ${liveBadge}
            </div>
            <div class="streamer-sub">
              <span>${esc(s.last_broadcast_label ? `최근 ${s.last_broadcast_label}` : `@${s.id}`)}</span>
            </div>
          </div>
          <div class="streamer-card-actions">
            <button class="quick-rec-btn ${quickCls}" data-quick-rec="${esc(s.id)}" title="${quickTitle}" type="button">${rec ? "■" : "●"}</button>
            <span class="streamer-hover-btns">
              <button class="btn-icon" data-edit-sid="${esc(s.id)}" title="수정" type="button">✎</button>
              <button class="btn-icon" data-del-sid="${esc(s.id)}" title="삭제" type="button">✕</button>
            </span>
          </div>
        </div>`;
    })
    .join("");

  renderHeroRecorder();
}

export function renderHeroRecorder() {
  const emptyEl = $("#heroEmptyState");
  const contentEl = $("#heroContent");

  const streamer = state.streamers.find((s) => s.id === state.selectedStreamerId) || state.streamers[0];
  if (!streamer) {
    emptyEl.classList.remove("hidden");
    contentEl.classList.add("hidden");
    updateHeroMetricsOnly();
    return;
  }
  emptyEl.classList.add("hidden");
  contentEl.classList.remove("hidden");

  const rec = getRecordingMap()[streamer.id];
  $("#heroAvatar").src = streamer.avatar_url;
  $("#heroName").textContent = streamer.name;
  $("#heroHandle").textContent = `@${streamer.id}`;

  const liveBadge = $("#heroLiveBadge");
  if (streamer.is_live === true) {
    liveBadge.className = "status-pill red";
    liveBadge.textContent = streamer.viewers ? `LIVE · ${streamer.viewers.toLocaleString()}` : "LIVE";
  } else if (streamer.is_live === false) {
    liveBadge.className = "status-pill gray";
    liveBadge.textContent = "OFFLINE";
  } else {
    liveBadge.className = "status-pill gray";
    liveBadge.textContent = "확인 중";
  }

  const heroCard = $("#heroRecorderCard");
  heroCard.classList.toggle("is-recording", Boolean(rec));
  $("#heroRecDot").classList.toggle("hidden", !rec);

  if (streamer.is_live && streamer.stream_title) {
    $("#heroStreamTitle").textContent = `${streamer.game ? `[${streamer.game}] ` : ""}${streamer.stream_title}`;
  } else if (streamer.last_broadcast_label) {
    $("#heroStreamTitle").textContent = `오프라인 · 최근 방송 ${streamer.last_broadcast_label}`;
  } else {
    $("#heroStreamTitle").textContent = "오프라인 · 지금 녹화를 켜두면 방송 시작을 자동 감지합니다.";
  }

  const btnRec = $("#btnRecordToggle");
  if (rec) {
    btnRec.className = "btn btn-danger btn-rec-fixed";
    btnRec.textContent = "안전 종료";
  } else {
    btnRec.className = "btn btn-primary btn-rec-fixed";
    btnRec.textContent = streamer.is_live ? "녹화 시작" : "녹화 대기";
  }
  $("#btnManualSplit").disabled = !(rec && rec.can_split);

  updateHeroMetricsOnly();

  const cfg = state.config || {};
  $("#configMiniChips").innerHTML = [
    `화질 ${cfg.quality || "best"}`,
    `분할 ${cfg.segment_duration || "01:00:00"}`,
    `프록시 ${cfg.use_adblock_proxy ? "ON" : "OFF"}`,
    `자동MP4 ${cfg.auto_convert_mp4 ? "ON" : "OFF"}`,
  ]
    .map((t) => `<span class="mini-chip">${esc(t)}</span>`)
    .join("");
}

export function updateHeroMetricsOnly() {
  const streamer = state.streamers.find((s) => s.id === state.selectedStreamerId) || state.streamers[0];
  if (streamer) {
    const rec = getRecordingMap()[streamer.id];
    $("#heroRecorderCard").classList.toggle("is-recording", Boolean(rec));
    $("#heroRecDot").classList.toggle("hidden", !rec);
    $("#btnManualSplit").disabled = !(rec && rec.can_split);

    if (rec) {
      $("#metricElapsed").textContent = rec.elapsed_hms;
      $("#metricStateSub").textContent = rec.state === "recording"
        ? `● Part #${String(rec.part_number).padStart(2, "0")} 녹화 중`
        : `● 방송 대기 (Part #${String(rec.part_number).padStart(2, "0")})`;
      $("#metricSize").textContent = rec.current_file_size;
      $("#metricPartSub").textContent = rec.saved_parts_count > 0
        ? `완료 ${rec.saved_parts_count}파트 · 총 ${rec.total_session_size}`
        : (rec.current_file_name || "수신 대기");
    } else {
      $("#metricElapsed").textContent = "00:00:00";
      $("#metricStateSub").textContent = "대기 중";
      $("#metricSize").textContent = "0 B";
      $("#metricPartSub").textContent = "분할 대기";
    }
  }

  const stripEl = $("#activeRecordingsStrip");
  if (state.recordings.length >= 2) {
    stripEl.classList.remove("hidden");
    const stripKey = state.recordings.map((r) => r.streamer_id).join(",");
    const canPatch = stripEl.dataset.recIds === stripKey && Boolean(stripEl.querySelector(".active-rec-items"));

    if (canPatch) {
      const countEl = stripEl.querySelector("[data-rec-count]");
      if (countEl) countEl.textContent = `● 동시 녹화 (${state.recordings.length})`;
      for (const r of state.recordings) {
        const metricsEl = stripEl.querySelector(`[data-rec-metrics="${CSS.escape(r.streamer_id)}"]`);
        if (metricsEl) metricsEl.textContent = `${r.elapsed_hms} · ${r.current_file_size}`;
      }
      return;
    }

    stripEl.dataset.recIds = stripKey;
    stripEl.innerHTML = `
      <div class="active-rec-items">
        <strong data-rec-count style="color:var(--red);font-size:12px;">● 동시 녹화 (${state.recordings.length})</strong>
        ${state.recordings
          .map(
            (r) => `
          <span class="active-rec-chip">
            <strong style="cursor:pointer" data-switch-rec="${esc(r.streamer_id)}">@${esc(r.streamer_id)}</strong>
            <span class="mono" data-rec-metrics="${esc(r.streamer_id)}">${esc(r.elapsed_hms)} · ${esc(r.current_file_size)}</span>
            <button class="btn btn-danger btn-xs" data-stop-rec="${esc(r.streamer_id)}" type="button">종료</button>
          </span>`
          )
          .join("")}
      </div>`;
  } else {
    stripEl.classList.add("hidden");
    stripEl.dataset.recIds = "";
    stripEl.innerHTML = "";
  }
}

export function renderLogs() {
  const box = $("#logViewer");
  const trimmed = state.logs.slice(-LOG_DOM_CAP);
  if (trimmed.length !== state.logs.length) state.logs = trimmed;
  if (!trimmed.length) {
    box.innerHTML = `<div class="muted-text">기록된 로그가 없습니다.</div>`;
    return;
  }
  box.innerHTML = trimmed
    .map((l) => `<div class="log-line"><span class="log-ts">[${esc(l.ts)}]</span>${esc(l.msg)}</div>`)
    .join("");
  box.scrollTop = box.scrollHeight;
}

export function appendLogLine(entry) {
  state.logs.push(entry);
  if (state.logs.length > LOG_DOM_CAP) state.logs.shift();
  const box = $("#logViewer");
  const nearBottom = box.scrollHeight - box.scrollTop - box.clientHeight <= 24;
  if (box.querySelector(".muted-text")) box.innerHTML = "";

  const row = document.createElement("div");
  row.className = "log-line";
  row.innerHTML = `<span class="log-ts">[${esc(entry.ts)}]</span>${esc(entry.msg)}`;
  box.appendChild(row);
  while (box.childElementCount > LOG_DOM_CAP) {
    box.firstElementChild.remove();
  }
  if (nearBottom) {
    box.scrollTop = box.scrollHeight;
  }
}

export async function selectStreamer(sid) {
  state.selectedStreamerId = sid;
  updateStreamerSelectionInPlace(sid);
  renderHeroRecorder();
  try {
    await api("/api/streamers/select", { method: "POST", body: JSON.stringify({ id: sid }) });
  } catch (e) {
    showToast(e.message, "err");
  }
}

export async function startRecording(sid) {
  try {
    await api("/api/recording/start", { method: "POST", body: JSON.stringify({ streamer_id: sid }) });
    showToast(`@${sid} 녹화를 시작했습니다.`);
  } catch (e) {
    showToast(e.message, "err");
  }
}

export async function stopRecording(sid) {
  try {
    await api("/api/recording/stop", { method: "POST", body: JSON.stringify({ streamer_id: sid }) });
    showToast(`@${sid} 녹화를 안전 종료합니다.`);
  } catch (e) {
    showToast(e.message, "err");
  }
}

// --------------------------------------------------------------------------
// Streamer Add / Edit Modal
// --------------------------------------------------------------------------
export function renderColorSwatches() {
  $("#colorSwatches").innerHTML = PROFILE_COLORS.map(
    (col) => `<button type="button" class="color-swatch ${col === state.modalColor ? "selected" : ""}" style="background:${col}" data-swatch="${col}"></button>`
  ).join("");
}

export function openStreamerModal(editProfile = null) {
  const idInput = $("#modalStreamerId");
  const nameInput = $("#modalStreamerName");
  if (editProfile) {
    $("#streamerModalTitle").textContent = "스트리머 정보 수정";
    $("#modalEditMode").value = editProfile.id;
    idInput.value = editProfile.id;
    idInput.disabled = true;
    nameInput.value = editProfile.name;
    state.modalColor = editProfile.color || PROFILE_COLORS[0];
  } else {
    $("#streamerModalTitle").textContent = "스트리머 추가";
    $("#modalEditMode").value = "";
    idInput.value = "";
    idInput.disabled = false;
    nameInput.value = "";
    state.modalColor = PROFILE_COLORS[state.streamers.length % PROFILE_COLORS.length];
  }
  renderColorSwatches();
  $("#streamerModalBackdrop").classList.remove("hidden");
  requestAnimationFrame(() => (editProfile ? nameInput : idInput).focus());
}

export function closeStreamerModal() {
  $("#streamerModalBackdrop").classList.add("hidden");
}

export function bindLiveEvents({ onJumpSettings }) {
  // Event delegation on #streamerList
  $("#streamerList").addEventListener("click", async (e) => {
    const quickBtn = e.target.closest("[data-quick-rec]");
    if (quickBtn) {
      e.stopPropagation();
      const sid = quickBtn.dataset.quickRec;
      if (getRecordingMap()[sid]) stopRecording(sid);
      else startRecording(sid);
      return;
    }

    const editBtn = e.target.closest("[data-edit-sid]");
    if (editBtn) {
      e.stopPropagation();
      const found = state.streamers.find((x) => x.id === editBtn.dataset.editSid);
      if (found) openStreamerModal(found);
      return;
    }

    const delBtn = e.target.closest("[data-del-sid]");
    if (delBtn) {
      e.stopPropagation();
      const sid = delBtn.dataset.delSid;
      if (!confirm(`@${sid} 스트리머를 삭제할까요?\n(기존 녹화 파일은 보존됩니다.)`)) return;
      try {
        await api(`/api/streamers/${encodeURIComponent(sid)}`, { method: "DELETE" });
        showToast(`@${sid} 삭제 완료`);
      } catch (err) {
        showToast(err.message, "err");
      }
      return;
    }

    const card = e.target.closest(".streamer-card[data-sid]");
    if (card) {
      selectStreamer(card.dataset.sid);
    }
  });

  // Event delegation on #activeRecordingsStrip
  $("#activeRecordingsStrip").addEventListener("click", (e) => {
    const switchEl = e.target.closest("[data-switch-rec]");
    if (switchEl) {
      selectStreamer(switchEl.dataset.switchRec);
      return;
    }
    const stopBtn = e.target.closest("[data-stop-rec]");
    if (stopBtn) {
      stopRecording(stopBtn.dataset.stopRec);
    }
  });

  // Event delegation on #colorSwatches
  $("#colorSwatches").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-swatch]");
    if (!btn) return;
    state.modalColor = btn.dataset.swatch;
    $$("#colorSwatches [data-swatch]").forEach((el) => {
      el.classList.toggle("selected", el.dataset.swatch === state.modalColor);
    });
  });

  $("#btnAddStreamer").addEventListener("click", () => openStreamerModal(null));
  $("#btnRefreshLive").addEventListener("click", async () => {
    try {
      await api("/api/streamers/refresh-live", { method: "POST" });
      showToast("방송 상태를 새로고침했습니다.");
    } catch (e) {
      showToast(e.message || "방송 상태 새로고침에 실패했습니다.", "err");
    }
  });
  $("#btnRecordToggle").addEventListener("click", () => {
    const sid = state.selectedStreamerId || (state.streamers[0] && state.streamers[0].id);
    if (!sid) return;
    if (getRecordingMap()[sid]) stopRecording(sid);
    else startRecording(sid);
  });
  $("#btnManualSplit").addEventListener("click", async () => {
    const sid = state.selectedStreamerId;
    if (!sid) return;
    try {
      const res = await api("/api/recording/split", { method: "POST", body: JSON.stringify({ streamer_id: sid }) });
      showToast(res.message);
    } catch (e) {
      showToast(e.message, "err");
    }
  });
  $("#btnOpenStreamerFolder").addEventListener("click", () =>
    api("/api/files/open-folder", {
      method: "POST",
      body: JSON.stringify({ streamer_id: state.selectedStreamerId || "all" }),
    }).catch((e) => showToast(e.message, "err"))
  );
  $("#btnJumpSettings").addEventListener("click", onJumpSettings);
  $("#btnClearLogs").addEventListener("click", async () => {
    try {
      await api("/api/logs/clear", { method: "POST" });
    } catch (e) {
      showToast(e.message || "로그 비우기에 실패했습니다.", "err");
    }
  });

  $("#btnCloseStreamerModal").addEventListener("click", closeStreamerModal);
  $("#btnCancelStreamerModal").addEventListener("click", closeStreamerModal);
  $("#streamerModalBackdrop").addEventListener("click", (e) => {
    if (e.target === $("#streamerModalBackdrop")) closeStreamerModal();
  });
  $("#streamerModalForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const editId = $("#modalEditMode").value;
    const rawId = $("#modalStreamerId").value.trim();
    const name = $("#modalStreamerName").value.trim();
    try {
      if (editId) {
        await api(`/api/streamers/${encodeURIComponent(editId)}`, {
          method: "PUT",
          body: JSON.stringify({ name, color: state.modalColor }),
        });
        showToast("스트리머 정보를 수정했습니다.");
      } else {
        await api("/api/streamers", {
          method: "POST",
          body: JSON.stringify({ id: rawId, name, color: state.modalColor }),
        });
        showToast("스트리머를 추가했습니다.");
      }
      closeStreamerModal();
    } catch (err) {
      showToast(err.message, "err");
    }
  });
}
