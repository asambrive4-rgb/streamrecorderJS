# -*- coding: utf-8 -*-
# 역할: VOD HLS 세그먼트 병렬 다운로드, 403 음소거 폴백, FFmpeg 병합 및 프로세스 종료 처리
"""VOD HLS parallel segment downloader, 403 unmute fallback, and FFmpeg MP4 muxer."""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import httpx

from .config import CREATE_NO_WINDOW, find_ffmpeg_exe
from .utils import USER_AGENT
from .vod_probe import (
    build_output_path,
    compute_merged_muted_ranges,
    derive_muted_fallbacks,
    derive_unmute_candidates,
    parse_hls_for_download,
)
from .vod_store import DownloadJob, save_video_muted_ranges


def terminate_process(proc: Optional[subprocess.Popen]) -> None:
    """Terminate a subprocess gracefully, falling back to kill() if it does not exit in time."""
    if not proc or proc.poll() is not None:
        return
    try:
        proc.terminate()
    except Exception:
        return
    try:
        proc.wait(timeout=3.0)
        return
    except subprocess.TimeoutExpired:
        pass
    except Exception:
        return
    try:
        proc.kill()
        proc.wait(timeout=2.0)
    except Exception:
        pass


async def download_binary_with_retry(
    client: httpx.AsyncClient,
    url: str,
    dest: Path,
    cancel_flag: threading.Event,
    is_stopping: Callable[[], bool],
    retries: int = 3,
) -> int:
    part_dest = dest.with_suffix(dest.suffix + ".part")

    def _write_sync(payload: bytes) -> int:
        part_dest.write_bytes(payload)
        os.replace(part_dest, dest)
        return len(payload)

    for attempt in range(retries):
        if cancel_flag.is_set() or is_stopping():
            return 0
        try:
            resp = await client.get(url)
            if resp.status_code == 200 and resp.content:
                return await asyncio.to_thread(_write_sync, resp.content)
            if resp.status_code in {403, 404, 410}:
                return 0
        except Exception:
            await asyncio.to_thread(part_dest.unlink, missing_ok=True)
        if attempt + 1 < retries:
            await asyncio.sleep(0.5 * (attempt + 1))
    await asyncio.to_thread(part_dest.unlink, missing_ok=True)
    return 0


def _build_local_m3u8(template_lines: List[str], seg_files: Dict[int, str]) -> List[str]:
    local_m3u8_lines: List[str] = []
    i_line = 0
    while i_line < len(template_lines):
        ln = template_lines[i_line]
        if (
            ln.startswith("#EXTINF:")
            and i_line + 1 < len(template_lines)
            and template_lines[i_line + 1].startswith("__SEG_")
        ):
            seg_idx = int(template_lines[i_line + 1].split("_")[3])
            if seg_idx in seg_files:
                local_m3u8_lines.append(ln)
                local_m3u8_lines.append(seg_files[seg_idx])
            i_line += 2
            continue
        if ln.startswith("__SEG_"):
            seg_idx = int(ln.split("_")[3])
            if seg_idx in seg_files:
                local_m3u8_lines.append(seg_files[seg_idx])
        else:
            local_m3u8_lines.append(ln)
        i_line += 1
    return local_m3u8_lines


async def execute_vod_job(
    job: DownloadJob,
    *,
    target_dir: Path,
    root_output_dir: Path,
    muted_ranges_path: Path,
    db_path: Path,
    cancel_flag: threading.Event,
    is_stopping: Callable[[], bool],
    update_job: Callable[..., Optional[Dict[str, Any]]],
    register_process: Callable[[subprocess.Popen], None],
    on_log: Callable[[str], None],
    on_library_changed: Optional[Callable[[], None]] = None,
) -> None:
    job_id = job.id
    ffmpeg_exe = find_ffmpeg_exe()
    if not ffmpeg_exe:
        update_job(
            job_id,
            status="failed",
            phase_message="FFmpeg 누락",
            error="MP4 병합에 필요한 FFmpeg가 감지되지 않았습니다.",
        )
        return

    target_dir.mkdir(parents=True, exist_ok=True)
    tmp_dir = target_dir / f".tmp_vod_{job_id}"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    for part_f in tmp_dir.glob("*.part"):
        part_f.unlink(missing_ok=True)

    out_path = build_output_path(
        target_dir,
        job.streamer_login,
        job.title,
        job.started_at,
        job.quality_id,
    )
    preserve_tmp_for_resume = False

    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(connect=10.0, read=25.0, write=10.0, pool=10.0),
            follow_redirects=True,
            limits=httpx.Limits(max_connections=16, max_keepalive_connections=12),
            headers={"User-Agent": USER_AGENT},
        ) as client:
            playlist_url = job.m3u8_url
            m3u8_text = ""

            if job.auto_unmute and job.unmuted_m3u8_url:
                try:
                    r_unm = await client.get(job.unmuted_m3u8_url)
                    if r_unm.status_code == 200 and "#EXTM3U" in r_unm.text:
                        playlist_url = job.unmuted_m3u8_url
                        m3u8_text = r_unm.text
                except Exception:
                    pass

            if not m3u8_text:
                r_pl = await client.get(playlist_url)
                if r_pl.status_code == 403:
                    raise RuntimeError(
                        "트위치 CDN에서 HTTP 403(한국 IP VOD 지역 제한 등 접근 차단)이 반환되어 다운로드할 수 없습니다."
                    )
                if r_pl.status_code != 200 or "#EXTM3U" not in r_pl.text:
                    raise RuntimeError(
                        f"트위치 CDN 플레이리스트를 불러오지 못했습니다 (HTTP {r_pl.status_code})."
                    )
                m3u8_text = r_pl.text

            if cancel_flag.is_set() or is_stopping():
                if is_stopping():
                    preserve_tmp_for_resume = True
                    update_job(
                        job_id,
                        status="queued",
                        phase_message="서버 종료로 일시정지 (재시작 시 이어받기)",
                        speed_bps=0.0,
                    )
                else:
                    update_job(job_id, status="cancelled", phase_message="취소됨", speed_bps=0.0)
                return

            template_lines, init_map, segments = parse_hls_for_download(m3u8_text, playlist_url)
            if not segments:
                raise RuntimeError("플레이리스트에서 다운로드할 영상 세그먼트를 찾지 못했습니다.")

            total_segs = len(segments)
            update_job(
                job_id,
                status="downloading",
                total_segments=total_segs,
                phase_message=f"다운로드 준비 중 (0 / {total_segs:,})",
                progress=1.0,
            )

            if init_map:
                remote_map, local_map = init_map
                map_dest = tmp_dir / local_map
                if not (map_dest.is_file() and map_dest.stat().st_size > 0):
                    ok_map = await download_binary_with_retry(
                        client, remote_map, map_dest, cancel_flag, is_stopping
                    )
                    if not ok_map:
                        if is_stopping():
                            preserve_tmp_for_resume = True
                            update_job(
                                job_id,
                                status="queued",
                                phase_message="서버 종료로 일시정지 (재시작 시 이어받기)",
                                speed_bps=0.0,
                            )
                            return
                        if cancel_flag.is_set():
                            update_job(job_id, status="cancelled", phase_message="취소됨", speed_bps=0.0)
                            return
                        raise RuntimeError("초기화 세그먼트(init.mp4) 다운로드에 실패했습니다.")

            seg_files: Dict[int, str] = {}
            muted_indices: set[int] = set()
            failed_segments: List[int] = []
            downloaded_count = 0
            resumed_count = 0
            total_bytes = 0
            newly_downloaded_bytes = 0
            unmuted_recovered = 0
            muted_kept = 0
            unmuted_403_streak = 0
            start_time = time.monotonic()
            last_emit = 0.0

            async def _process_segment(idx: int, remote_url: str, orig_uri: str, _dur: float) -> None:
                nonlocal downloaded_count, resumed_count, total_bytes, newly_downloaded_bytes
                nonlocal unmuted_recovered, muted_kept, unmuted_403_streak, last_emit
                if cancel_flag.is_set() or is_stopping():
                    return

                ext = Path(urllib.parse.urlparse(orig_uri).path).suffix or ".ts"
                local_name = f"seg_{idx:06d}{ext}"
                dest = tmp_dir / local_name
                is_muted_tagged = "-muted." in orig_uri
                is_unmuted_tagged = "-unmuted." in orig_uri

                if dest.is_file():
                    existing_sz = dest.stat().st_size
                    if existing_sz > 0:
                        seg_files[idx] = local_name
                        downloaded_count += 1
                        resumed_count += 1
                        total_bytes += existing_sz
                        if is_muted_tagged or is_unmuted_tagged:
                            muted_kept += 1
                            muted_indices.add(idx)
                        return

                urls_to_try: List[Tuple[str, bool]] = []
                if is_muted_tagged:
                    if job.auto_unmute and unmuted_403_streak < 5:
                        for cand_uri in derive_unmute_candidates(orig_uri):
                            urls_to_try.append((urllib.parse.urljoin(playlist_url, cand_uri), True))
                    urls_to_try.append((remote_url, False))
                elif is_unmuted_tagged:
                    fallbacks = [
                        (urllib.parse.urljoin(playlist_url, fb_uri), False)
                        for fb_uri in derive_muted_fallbacks(orig_uri)
                    ]
                    if job.auto_unmute and unmuted_403_streak < 5:
                        urls_to_try.append((remote_url, True))
                        urls_to_try.extend(fallbacks)
                    else:
                        urls_to_try.extend(fallbacks)
                        urls_to_try.append((remote_url, True))
                else:
                    urls_to_try.append((remote_url, False))

                written_bytes = 0
                used_unmute = False
                succeeded = False
                for pos, (cand_url, is_unmute_try) in enumerate(urls_to_try):
                    if cancel_flag.is_set() or is_stopping():
                        return
                    has_fallback = pos + 1 < len(urls_to_try)
                    retries = 1 if (is_unmute_try and has_fallback) else 3
                    size = await download_binary_with_retry(
                        client, cand_url, dest, cancel_flag, is_stopping, retries=retries
                    )
                    if size > 0:
                        written_bytes = size
                        used_unmute = is_unmute_try
                        succeeded = True
                        if is_unmute_try:
                            unmuted_403_streak = 0
                        break
                    if is_unmute_try and has_fallback:
                        unmuted_403_streak += 1

                if cancel_flag.is_set() or is_stopping():
                    return

                if succeeded:
                    seg_files[idx] = local_name
                    downloaded_count += 1
                    total_bytes += written_bytes
                    newly_downloaded_bytes += written_bytes
                    if is_muted_tagged or is_unmuted_tagged:
                        if used_unmute:
                            unmuted_recovered += 1
                        else:
                            muted_kept += 1
                            muted_indices.add(idx)
                else:
                    failed_segments.append(idx)

                now_mono = time.monotonic()
                if (now_mono - last_emit) >= 0.4 or downloaded_count == total_segs:
                    last_emit = now_mono
                    elapsed = max(0.1, now_mono - start_time)
                    speed = newly_downloaded_bytes / elapsed
                    pct = 1.0 + (downloaded_count / total_segs) * 93.0
                    msg = (
                        f"이어받기 중 ({downloaded_count:,} / {total_segs:,} · 기존 {resumed_count:,}재사용)"
                        if resumed_count > 0
                        else f"다운로드 중 ({downloaded_count:,} / {total_segs:,})"
                    )
                    update_job(
                        job_id,
                        downloaded_segments=downloaded_count,
                        downloaded_bytes=total_bytes,
                        speed_bps=speed,
                        unmuted_segments_recovered=unmuted_recovered,
                        muted_segments_kept=muted_kept,
                        progress=round(min(94.0, pct), 1),
                        phase_message=msg,
                    )

            seg_iter = iter(segments)

            async def _worker() -> None:
                for idx, remote_url, orig_uri, dur in seg_iter:
                    if cancel_flag.is_set() or is_stopping():
                        break
                    await _process_segment(idx, remote_url, orig_uri, dur)

            worker_count = min(8, len(segments))
            await asyncio.gather(*(_worker() for _ in range(worker_count)))

            if is_stopping():
                preserve_tmp_for_resume = True
                pct = round(min(94.0, 1.0 + (downloaded_count / max(1, total_segs)) * 93.0), 1)
                update_job(
                    job_id,
                    status="queued",
                    downloaded_segments=downloaded_count,
                    downloaded_bytes=total_bytes,
                    progress=pct,
                    phase_message=f"일시정지됨 ({downloaded_count:,}/{total_segs:,} · 재시작 시 이어받기)",
                    speed_bps=0.0,
                )
                return

            if cancel_flag.is_set():
                update_job(job_id, status="cancelled", phase_message="취소됨", speed_bps=0.0)
                return

            if not seg_files or (len(failed_segments) / total_segs) > 0.05:
                raise RuntimeError(
                    f"일부 영상 구간 손실로 다운로드가 중단되었습니다 "
                    f"(실패 {len(failed_segments)} / 전체 {total_segs} 구간)."
                )

            local_m3u8_lines = _build_local_m3u8(template_lines, seg_files)
            local_playlist = tmp_dir / "local_playlist.m3u8"
            await asyncio.to_thread(
                local_playlist.write_text,
                "\n".join(local_m3u8_lines) + "\n",
                "utf-8",
            )

        update_job(
            job_id,
            status="muxing",
            progress=95.0,
            speed_bps=0.0,
            phase_message="MP4 무손실 병합 중...",
        )

        sample_file = next(iter(seg_files.values()))
        is_ts = sample_file.lower().endswith(".ts")
        cmd = [
            ffmpeg_exe,
            "-y",
            "-hide_banner",
            "-loglevel", "error",
            "-protocol_whitelist", "file,crypto,data",
            "-allowed_extensions", "ALL",
            "-i", str(local_playlist),
            "-c", "copy",
        ]
        if is_ts:
            cmd.extend(["-bsf:a", "aac_adtstoasc"])
        cmd.extend(["-movflags", "+faststart", str(out_path)])

        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=CREATE_NO_WINDOW,
        )
        register_process(proc)

        _, stderr_bytes = await asyncio.to_thread(proc.communicate)

        if is_stopping():
            preserve_tmp_for_resume = True
            out_path.unlink(missing_ok=True)
            update_job(
                job_id,
                status="queued",
                progress=94.0,
                phase_message="병합 전 일시정지됨 (재시작 시 바로 MP4 병합)",
                speed_bps=0.0,
            )
            return

        if cancel_flag.is_set():
            out_path.unlink(missing_ok=True)
            update_job(job_id, status="cancelled", phase_message="취소됨")
            return

        if proc.returncode != 0 or not out_path.exists() or out_path.stat().st_size == 0:
            err_msg = (stderr_bytes or b"").decode("utf-8", errors="ignore").strip()
            out_path.unlink(missing_ok=True)
            raise RuntimeError(f"MP4 병합 실패: {err_msg[:220] if err_msg else f'코드 {proc.returncode}'}")

        muted_ranges = compute_merged_muted_ranges(segments, seg_files, muted_indices)
        if muted_ranges:
            save_video_muted_ranges(
                root_output_dir,
                out_path,
                muted_ranges,
                store_path=muted_ranges_path,
                db_path=db_path,
            )

        final_size = out_path.stat().st_size
        summary = "MP4 저장 완료"
        if unmuted_recovered > 0:
            summary += f" (음소거 {unmuted_recovered}구간 복구)"
        elif muted_kept > 0 and job.is_muted_source:
            summary += f" (음소거 {muted_kept}구간 원본 폴백)"
        if failed_segments:
            summary += f" · 경미 손실 {len(failed_segments)}구간 건너뜀"

        shutil.rmtree(tmp_dir, ignore_errors=True)
        update_job(
            job_id,
            status="completed",
            progress=100.0,
            phase_message=summary,
            output_path=str(out_path),
            output_filename=out_path.name,
            file_size_bytes=final_size,
            speed_bps=0.0,
            error=None,
        )
        on_log(f"[VOD 저장 완료] {out_path.name}")
        if on_library_changed:
            on_library_changed()
    finally:
        if not preserve_tmp_for_resume:
            shutil.rmtree(tmp_dir, ignore_errors=True)
