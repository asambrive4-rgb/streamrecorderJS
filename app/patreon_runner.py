# -*- coding: utf-8 -*-
# 역할: yt-dlp 명령 구성, 서브프로세스 실행, 진행률 파싱 및 프로세스 트리 강제 종료 처리
"""yt-dlp command builder, subprocess runner, and process-tree termination for Patreon/YouTube/Patreaction."""

from __future__ import annotations

import re
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from .config import CREATE_NO_WINDOW, find_ffmpeg_exe, find_yt_dlp_exe
from .patreon_parser import (
    PatreonJob,
    escape_ytdlp_template,
    sanitize_filename_stem,
)

ITEM_PROGRESS_RE = re.compile(r"\[download\]\s+Downloading\s+item\s+(\d+)\s+of\s+(\d+)", re.IGNORECASE)
PCT_PROGRESS_RE = re.compile(
    r"\[download\]\s+(\d+(?:\.\d+)?)%\s+of\s+~?\s*([0-9.]+[A-Za-z]+)(?:\s+at\s+([0-9.]+[A-Za-z]+/s))?",
    re.IGNORECASE,
)
DEST_RE = re.compile(r"\[download\]\s+Destination:\s+(.+)$")
ALREADY_ARCHIVE_RE = re.compile(r"has already been recorded in the archive", re.IGNORECASE)
ALREADY_DOWNLOADED_RE = re.compile(r"has already been downloaded", re.IGNORECASE)
MERGER_RE = re.compile(r'\[Merger\]\s+Merging formats into\s+"(.+)"', re.IGNORECASE)
SAVED_MARKER_PREFIX = "PATREON_SAVED_FILE::"


def kill_process_tree(proc: Optional[subprocess.Popen]) -> None:
    if not proc:
        return
    try:
        if proc.poll() is not None:
            return
    except Exception:
        return
    try:
        if sys.platform == "win32":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=6,
                creationflags=CREATE_NO_WINDOW,
            )
        else:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def build_yt_dlp_command(
    job: PatreonJob,
    base_dir: Path,
    tmp_dir: Path,
    *,
    concurrent_fragments: int,
    cookies_path: Path,
    archive_path: Path,
) -> List[str]:
    yt_dlp_exe = find_yt_dlp_exe()
    cmd = [yt_dlp_exe] if yt_dlp_exe else [sys.executable, "-m", "yt_dlp"]

    ffmpeg_exe = find_ffmpeg_exe()
    if ffmpeg_exe:
        cmd += ["--ffmpeg-location", str(Path(ffmpeg_exe).parent)]

    is_youtube = job.source == "youtube"
    is_patreaction = job.source == "patreaction"
    fb = "youtube" if is_youtube else ("patreaction" if is_patreaction else "patreon")

    if is_patreaction:
        folder_expr = escape_ytdlp_template(job.creator_folder or "Patreaction")
        safe_title = sanitize_filename_stem(job.title, max_len=100)
        today = datetime.now().strftime("%Y-%m-%d")
        title_tpl = escape_ytdlp_template(safe_title) if safe_title else "%(title).100B"
        out_template = str(
            base_dir
            / folder_expr
            / f"[{today}] {title_tpl} [%(id).24s].%(ext)s"
        )
        creator_marker = escape_ytdlp_template(job.creator_name or "Patreaction")
        title_marker = escape_ytdlp_template(safe_title) if safe_title else "%(title)s"
        print_marker = f"after_move:{SAVED_MARKER_PREFIX}%(filepath)s::{creator_marker}::{title_marker}"
    else:
        folder_expr = job.creator_folder if job.creator_folder else f"%(channel,uploader,creator|{fb})s"
        out_template = str(
            base_dir
            / folder_expr
            / f"[%(upload_date>%Y-%m-%d|NA)s] %(channel,uploader,creator|{fb})s - %(title).100B [%(id)s].%(ext)s"
        )
        print_marker = f"after_move:{SAVED_MARKER_PREFIX}%(filepath)s::%(channel,uploader,creator|{fb})s::%(title)s"

    conc_frags = max(1, min(16, concurrent_fragments))
    cmd += [
        "--newline",
        "--progress",
        "--windows-filenames",
        "--concurrent-fragments",
        str(conc_frags),
        "--retries",
        "10",
        "--fragment-retries",
        "10",
        "--no-write-info-json",
        "--no-write-thumbnail",
        "--no-write-description",
        "--no-write-comments",
        "--no-write-subs",
        "-f",
        "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best[ext=mp4]/best",
        "--merge-output-format",
        "mp4",
        "-P",
        f"temp:{tmp_dir}",
        "-o",
        out_template,
        "--print",
        print_marker,
    ]

    if is_patreaction:
        cmd += ["--referer", job.referer or "https://www.patreon.com/", "--no-playlist"]
        if job.skip_duplicates:
            cmd += ["--no-overwrites"]
    else:
        if not is_youtube and cookies_path.is_file():
            cmd += ["--cookies", str(cookies_path)]

        if job.skip_duplicates:
            cmd += ["--download-archive", str(archive_path), "--no-overwrites"]

        if not is_youtube and not job.include_embeds:
            cmd += ["--match-filter", "extractor_key ~= '(?i)^patreon'"]

        if is_youtube and job.kind == "video":
            cmd += ["--no-playlist"]

        if job.kind in ("creator", "playlist", "channel"):
            cmd += ["--ignore-errors"]

    cmd.append(job.url)
    return cmd


def execute_yt_dlp_command(
    cmd: List[str],
    *,
    cancel_event: threading.Event,
    stop_event: threading.Event,
    register_process: Callable[[subprocess.Popen], bool],
    on_line: Callable[[str, float], None],
) -> Tuple[int, str]:
    """Run yt-dlp process, stream lines to callback, and guarantee cleanup."""
    captured_lines: List[str] = []
    proc: Optional[subprocess.Popen] = None
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            creationflags=CREATE_NO_WINDOW,
        )
        should_cancel = register_process(proc)
        if should_cancel:
            cancel_event.set()
            kill_process_tree(proc)
        else:
            assert proc.stdout is not None
            for raw_line in proc.stdout:
                line = raw_line.strip()
                if not line:
                    continue
                captured_lines.append(line)
                if len(captured_lines) > 200:
                    captured_lines = captured_lines[-200:]

                if cancel_event.is_set() or stop_event.is_set():
                    kill_process_tree(proc)
                    break

                on_line(line, time.time())

        try:
            rc = proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            kill_process_tree(proc)
            try:
                rc = proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                rc = -1
        return rc, "\n".join(captured_lines)
    finally:
        if proc is not None:
            if proc.stdout is not None:
                try:
                    proc.stdout.close()
                except Exception:
                    pass
            if proc.poll() is None:
                kill_process_tree(proc)
