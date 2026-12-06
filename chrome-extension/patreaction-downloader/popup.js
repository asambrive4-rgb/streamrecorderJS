import { DEFAULT_REFERER, groupStreamsByVideo } from "./stream_utils.js";

const serverBadge = document.getElementById("serverBadge");
const openDashboardBtn = document.getElementById("openDashboardBtn");
const toggleSettingsBtn = document.getElementById("toggleSettingsBtn");
const settingsPanel = document.getElementById("settingsPanel");
const serverUrlInput = document.getElementById("serverUrlInput");
const saveServerBtn = document.getElementById("saveServerBtn");
const settingsStatus = document.getElementById("settingsStatus");

const metaSection = document.getElementById("metaSection");
const metaSourceBadge = document.getElementById("metaSourceBadge");
const creatorInput = document.getElementById("creatorInput");
const titleInput = document.getElementById("titleInput");

const streamCountLabel = document.getElementById("streamCountLabel");
const rescanBtn = document.getElementById("rescanBtn");
const clearBtn = document.getElementById("clearBtn");
const emptyState = document.getElementById("emptyState");
const streamList = document.getElementById("streamList");
const toastBar = document.getElementById("toastBar");

let state = {
  tabId: null,
  tabUrl: "",
  isPatreaction: false,
  videoGroups: [],
  serverUrl: "http://127.0.0.1:8765",
  serverOnline: false,
};

let toastTimer = null;

function showToast(message, kind = "ok") {
  toastBar.textContent = message;
  toastBar.className = `toast ${kind === "err" ? "toast-err" : "toast-ok"}`;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    toastBar.className = "toast hidden";
  }, 3500);
}

function sendMsg(payload) {
  return new Promise((resolve) => {
    chrome.runtime.sendMessage(payload, (resp) => resolve(resp || {}));
  });
}

function sanitizeFileStem(raw) {
  const cleaned = String(raw || "")
    .replace(/[\\/:*?"<>|]/g, "_")
    .replace(/\s+/g, " ")
    .replace(/^\.+|\.+$/g, "")
    .trim();
  return (cleaned || "patreaction_video").slice(0, 100);
}

function quoteCmdArg(val) {
  return `"${String(val || "").replace(/"/g, '\\"')}"`;
}

function buildYtDlpCommand(variant) {
  const titleStem = sanitizeFileStem(titleInput.value);
  const outName = `${titleStem}.%(ext)s`;
  return [
    "yt-dlp",
    "--referer",
    quoteCmdArg(variant.referer || DEFAULT_REFERER),
    "-f",
    '"bestvideo+bestaudio/best"',
    "--merge-output-format",
    "mp4",
    "-o",
    quoteCmdArg(outName),
    quoteCmdArg(variant.url),
  ].join(" ");
}

async function copyCommand(variant) {
  const cmd = buildYtDlpCommand(variant);
  try {
    await navigator.clipboard.writeText(cmd);
    showToast("yt-dlp 명령어를 클립보드에 복사했습니다.");
  } catch {
    showToast("클립보드 복사에 실패했습니다.", "err");
  }
}

function updateServerBadge(online, errorMsg = "") {
  state.serverOnline = online;
  if (online) {
    serverBadge.textContent = "서버 연결됨";
    serverBadge.className = "badge badge-online";
    serverBadge.title = state.serverUrl;
  } else {
    serverBadge.textContent = "서버 꺼짐";
    serverBadge.className = "badge badge-offline";
    serverBadge.title = errorMsg || "폴백 모드 (MP4 직접 저장 / yt-dlp 명령어 복사)";
  }
}

function updateMetaSourceBadge(metaSource, hasCreator, hasTitle) {
  if (!hasCreator && !hasTitle) {
    metaSourceBadge.classList.add("hidden");
    metaSourceBadge.textContent = "";
    return;
  }
  const labels = {
    page: "페이지 자동 채움",
    opener: "원본 글에서 자동 채움",
    linked_post: "원본 글에서 자동 채움",
    recent_post: "최근 본 글에서 채움",
  };
  metaSourceBadge.textContent = labels[metaSource] || "자동 채움";
  metaSourceBadge.classList.remove("hidden");
}

function renderVideoGroups() {
  streamList.innerHTML = "";
  const count = state.videoGroups.length;
  streamCountLabel.textContent = `감지된 영상 (${count})`;
  clearBtn.classList.toggle("hidden", count === 0);
  rescanBtn.classList.toggle("hidden", !state.isPatreaction);

  if (!state.isPatreaction && count === 0) {
    emptyState.classList.remove("hidden");
    emptyState.textContent =
      "현재 탭은 Patreaction 페이지가 아닙니다. patreaction.com 영상 페이지에서 재생 후 다시 열어 주세요.";
    metaSection.classList.add("hidden");
    return;
  }

  metaSection.classList.remove("hidden");

  if (count === 0) {
    emptyState.classList.remove("hidden");
    emptyState.textContent =
      "아직 감지된 영상 스트림이 없습니다. 페이지에서 영상을 재생(▶)한 뒤 '다시 스캔'을 누르거나 팝업을 다시 열어 주세요.";
    return;
  }

  emptyState.classList.add("hidden");

  state.videoGroups.forEach((group, groupIndex) => {
    let selectedVariant = group.defaultVariant;

    const card = document.createElement("div");
    card.className = "stream-card";

    const top = document.createElement("div");
    top.className = "stream-top";

    const tags = document.createElement("div");
    tags.className = "stream-tags";

    const hostTag = document.createElement("span");
    hostTag.className = "tag tag-host";

    const fmtTag = document.createElement("span");
    fmtTag.className = "tag tag-format";

    const qualityTag = document.createElement("span");
    qualityTag.className = "tag tag-quality";

    tags.append(hostTag, fmtTag, qualityTag);
    top.append(tags);

    const urlLine = document.createElement("div");
    urlLine.className = "stream-url";

    const actions = document.createElement("div");
    actions.className = "stream-actions";

    const primaryBtn = document.createElement("button");
    primaryBtn.className = "btn btn-primary";

    const secondaryBtn = document.createElement("button");
    secondaryBtn.className = "btn btn-secondary";

    function syncSelectedDisplay(resetButtonState = false) {
      hostTag.textContent = selectedVariant.hostType || group.hostType;
      fmtTag.textContent = selectedVariant.format;
      const isDefault = selectedVariant.url === group.defaultVariant.url;
      qualityTag.textContent = isDefault
        ? `최고화질 · ${selectedVariant.qualityLabel}`
        : selectedVariant.qualityLabel;
      urlLine.textContent = selectedVariant.url;
      urlLine.title = selectedVariant.url;

      if (resetButtonState) {
        primaryBtn.disabled = false;
        if (state.serverOnline) {
          primaryBtn.textContent = "서버로 다운로드";
        } else if (selectedVariant.isDirectDownloadable) {
          primaryBtn.textContent = "직접 다운로드 (MP4)";
        } else {
          primaryBtn.textContent = "yt-dlp 명령어 복사";
        }
      }
    }

    if (state.serverOnline) {
      primaryBtn.textContent = "서버로 다운로드";
      primaryBtn.addEventListener("click", async () => {
        primaryBtn.disabled = true;
        primaryBtn.textContent = "등록 중...";
        const resp = await sendMsg({
          type: "ENQUEUE_SERVER",
          url: selectedVariant.url,
          referer: selectedVariant.referer || DEFAULT_REFERER,
          title: titleInput.value.trim(),
          creatorName: creatorInput.value.trim(),
          pageUrl: state.tabUrl,
        });
        if (resp.ok) {
          primaryBtn.textContent = "대기열 등록 완료";
          showToast("streamrecorderJS Patreon 대기열에 추가했습니다.");
        } else {
          primaryBtn.disabled = false;
          primaryBtn.textContent = "서버로 다운로드";
          showToast(resp.error || "서버 등록에 실패했습니다.", "err");
        }
      });

      secondaryBtn.textContent = "yt-dlp 복사";
      secondaryBtn.addEventListener("click", () => void copyCommand(selectedVariant));
      actions.append(primaryBtn, secondaryBtn);
    } else if (selectedVariant.isDirectDownloadable) {
      primaryBtn.textContent = "직접 다운로드 (MP4)";
      primaryBtn.addEventListener("click", async () => {
        if (!selectedVariant.isDirectDownloadable) {
          await copyCommand(selectedVariant);
          return;
        }
        primaryBtn.disabled = true;
        const resp = await sendMsg({
          type: "DIRECT_DOWNLOAD",
          url: selectedVariant.url,
          title: titleInput.value.trim(),
        });
        primaryBtn.disabled = false;
        if (resp.ok) {
          showToast(`브라우저 다운로드를 시작했습니다 (${resp.filename}).`);
        } else {
          showToast(resp.error || "브라우저 다운로드에 실패했습니다.", "err");
        }
      });

      secondaryBtn.textContent = "yt-dlp 복사";
      secondaryBtn.addEventListener("click", () => void copyCommand(selectedVariant));
      actions.append(primaryBtn, secondaryBtn);
    } else {
      primaryBtn.textContent = "yt-dlp 명령어 복사";
      primaryBtn.addEventListener("click", async () => {
        if (!state.serverOnline && selectedVariant.isDirectDownloadable) {
          primaryBtn.disabled = true;
          const resp = await sendMsg({
            type: "DIRECT_DOWNLOAD",
            url: selectedVariant.url,
            title: titleInput.value.trim(),
          });
          primaryBtn.disabled = false;
          if (resp.ok) {
            showToast(`브라우저 다운로드를 시작했습니다 (${resp.filename}).`);
          } else {
            showToast(resp.error || "브라우저 다운로드에 실패했습니다.", "err");
          }
        } else {
          await copyCommand(selectedVariant);
        }
      });
      actions.append(primaryBtn);
    }

    syncSelectedDisplay(false);
    card.append(top, urlLine, actions);

    // Radio quality selector menu (collapsed by default; highest quality selected)
    if (group.variants.length > 1) {
      let menuOpen = false;
      const toggleBtn = document.createElement("button");
      toggleBtn.type = "button";
      toggleBtn.className = "quality-toggle";
      toggleBtn.textContent = `화질 선택 (${group.variants.length}개) ▾`;

      const menu = document.createElement("div");
      menu.className = "quality-menu hidden";

      group.variants.forEach((variant, vIdx) => {
        const optionLabel = document.createElement("label");
        optionLabel.className = "quality-option";

        const radio = document.createElement("input");
        radio.type = "radio";
        radio.name = `quality-${groupIndex}`;
        radio.value = variant.url;
        radio.checked = vIdx === 0;

        radio.addEventListener("change", () => {
          if (!radio.checked) return;
          selectedVariant = variant;
          syncSelectedDisplay(true);
        });

        const textSpan = document.createElement("span");
        textSpan.textContent =
          vIdx === 0 ? `${variant.qualityLabel} (기본 · 최고화질)` : variant.qualityLabel;

        const metaSpan = document.createElement("span");
        metaSpan.className = "quality-option-meta";
        metaSpan.textContent = variant.format;

        optionLabel.append(radio, textSpan, metaSpan);
        menu.append(optionLabel);
      });

      toggleBtn.addEventListener("click", () => {
        menuOpen = !menuOpen;
        menu.classList.toggle("hidden", !menuOpen);
        toggleBtn.textContent = menuOpen
          ? `화질 선택 (${group.variants.length}개) ▴`
          : `화질 선택 (${group.variants.length}개) ▾`;
      });

      card.append(toggleBtn, menu);
    }

    streamList.append(card);
  });
}

toggleSettingsBtn.addEventListener("click", () => {
  settingsPanel.classList.toggle("hidden");
});

openDashboardBtn.addEventListener("click", () => {
  chrome.tabs.create({ url: `${state.serverUrl}/#patreon` });
});

saveServerBtn.addEventListener("click", async () => {
  settingsStatus.textContent = "저장 및 확인 중...";
  const resp = await sendMsg({
    type: "SAVE_SERVER_URL",
    serverUrl: serverUrlInput.value,
  });
  if (!resp.ok) {
    settingsStatus.textContent = resp.error || "저장에 실패했습니다.";
    return;
  }
  state.serverUrl = resp.serverUrl;
  serverUrlInput.value = resp.serverUrl;
  updateServerBadge(Boolean(resp.health?.online), resp.health?.error || "");
  settingsStatus.textContent = resp.health?.online
    ? "저장 완료 · 서버 연결됨"
    : "저장 완료 · 서버 응답 없음 (폴백 모드)";
  renderVideoGroups();
});

rescanBtn.addEventListener("click", async () => {
  rescanBtn.disabled = true;
  await refreshTabState({ preserveEdits: true });
  rescanBtn.disabled = false;
  showToast(
    state.videoGroups.length > 0
      ? `영상 ${state.videoGroups.length}건을 찾았습니다.`
      : "새로 감지된 영상이 없습니다.",
    state.videoGroups.length > 0 ? "ok" : "err"
  );
});

clearBtn.addEventListener("click", async () => {
  if (state.tabId === null) return;
  await sendMsg({ type: "CLEAR_TAB_STREAMS", tabId: state.tabId });
  state.videoGroups = [];
  renderVideoGroups();
  showToast("감지된 목록을 비웠습니다.");
});

async function refreshTabState({ preserveEdits = false } = {}) {
  const tabState = await sendMsg({ type: "GET_TAB_STATE" });
  state.tabId = tabState.tabId ?? null;
  state.tabUrl = tabState.tabUrl || "";
  state.isPatreaction = Boolean(tabState.isPatreaction);
  state.serverUrl = tabState.serverUrl || "http://127.0.0.1:8765";

  if (Array.isArray(tabState.videoGroups)) {
    state.videoGroups = tabState.videoGroups;
  } else {
    state.videoGroups = groupStreamsByVideo(tabState.streams || []);
  }

  serverUrlInput.value = state.serverUrl;
  const detectedCreator = String(tabState.pageCreator || "").trim();
  const detectedTitle = String(tabState.pageTitle || "").trim();

  if (!preserveEdits || !creatorInput.value.trim() || creatorInput.value.trim() === "Patreaction") {
    creatorInput.value = detectedCreator || "Patreaction";
  }
  if (!preserveEdits || !titleInput.value.trim()) {
    titleInput.value = detectedTitle;
  }
  updateMetaSourceBadge(tabState.metaSource || "", Boolean(detectedCreator), Boolean(detectedTitle));

  const health = await sendMsg({ type: "CHECK_SERVER", serverUrl: state.serverUrl });
  updateServerBadge(Boolean(health.online), health.error || "");
  renderVideoGroups();
}

void refreshTabState();
