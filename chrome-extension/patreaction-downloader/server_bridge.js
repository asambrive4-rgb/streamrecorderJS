// 역할: 로컬 streamrecorderJS 서버 헬스 체크 및 다운로드 대기열 전송 브리지 모듈

export async function checkServerHealth(serverUrl) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 2500);
  try {
    const resp = await fetch(`${serverUrl}/api/health`, {
      method: "GET",
      signal: controller.signal,
    });
    const data = await resp.json().catch(() => ({}));
    return {
      online: resp.ok && Boolean(data?.ok),
      status: resp.status,
      app: data?.app || "",
      ffmpegReady: Boolean(data?.ffmpeg_ready),
      error: resp.ok ? "" : data?.error || `HTTP ${resp.status}`,
    };
  } catch (err) {
    return {
      online: false,
      status: 0,
      app: "",
      ffmpegReady: false,
      error: err?.name === "AbortError" ? "응답 시간 초과" : "서버에 연결할 수 없습니다.",
    };
  } finally {
    clearTimeout(timer);
  }
}

export async function enqueueToLocalServer(serverUrl, payload) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 5000);
  try {
    const resp = await fetch(`${serverUrl}/api/patreon/downloads/direct`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      signal: controller.signal,
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      return {
        ok: false,
        status: resp.status,
        error: data?.error || `서버 오류 (HTTP ${resp.status})`,
      };
    }
    return { ok: true, status: resp.status, data };
  } catch (err) {
    return {
      ok: false,
      status: 0,
      error: err?.name === "AbortError" ? "서버 요청 시간 초과" : "streamrecorderJS 서버 연결 실패",
    };
  } finally {
    clearTimeout(timer);
  }
}
