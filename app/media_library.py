"""Media library scanning, path resolution, and range parsing."""

from __future__ import annotations

import datetime
import os
import time
import urllib.parse
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .config import AVATAR_CACHE_DIR, ConfigStore
from .media_common import MUTED_RANGES_FILE, VIDEO_EXTENSIONS
from .media_state import MetadataAndThumbCache, ProgressStore
from .utils import FILENAME_REC_RE, FILENAME_VOD_RE, MutedRangesStore


def _parse_range_header(range_header: str, file_size: int) -> Optional[Tuple[int, int]]:
    if not range_header or not range_header.lower().startswith("bytes="):
        return None
    spec = range_header[6:].strip().split(",", 1)[0].strip()
    if "-" not in spec:
        return None
    start_s, end_s = [x.strip() for x in spec.split("-", 1)]
    try:
        if start_s == "":
            suffix = int(end_s)
            if suffix <= 0:
                return None
            start = max(0, file_size - suffix)
            end = file_size - 1
        else:
            start = int(start_s)
            end = int(end_s) if end_s else file_size - 1
            if end >= file_size:
                end = file_size - 1
        if start < 0 or start > end or start >= file_size:
            return None
        return start, end
    except ValueError:
        return None


class MediaLibraryProvider:
    """Scans recordings for playable MP4/video files and resolves safe stream paths."""

    def __init__(
        self,
        config_store: ConfigStore,
        progress_store: Optional[ProgressStore] = None,
        meta_cache: Optional[MetadataAndThumbCache] = None,
        on_changed: Optional[Callable[[], None]] = None,
        muted_ranges_file: Path = MUTED_RANGES_FILE,
        db_path: Optional[Path] = None,
    ) -> None:
        self._config = config_store
        self.progress = progress_store or ProgressStore(db_path=db_path)
        self.meta_cache = meta_cache or MetadataAndThumbCache()
        self._on_changed = on_changed
        self._muted_ranges_file = Path(muted_ranges_file)
        self._muted_store = MutedRangesStore(self._muted_ranges_file, db_path=db_path)

    def _load_muted_ranges(self) -> Dict[str, List[List[float]]]:
        return self._muted_store.load_all()

    def _delete_muted_ranges(self, rel_path: str) -> None:
        self._muted_store.delete_ranges(rel_path)

    def delete_video(self, rel_path: str) -> Tuple[bool, str]:
        resolved = self.resolve_video_path(rel_path)
        if not resolved:
            return False, "삭제할 영상 파일을 찾을 수 없습니다."
        clean_rel, abs_path = resolved
        # Brief retry loop on Windows in case a streaming Range socket is still closing its file handle
        last_err: Optional[Exception] = None
        for attempt in range(5):
            try:
                abs_path.unlink()
                last_err = None
                break
            except PermissionError as exc:
                last_err = exc
                time.sleep(0.15 * (attempt + 1))
            except OSError as exc:
                return False, f"파일 삭제 실패: {exc}"
        if last_err is not None:
            return False, "파일이 다른 프로그램에서 사용 중이어서 삭제할 수 없습니다."

        self.progress.delete_progress(clean_rel)
        self.meta_cache.remove_cached(clean_rel)
        self._delete_muted_ranges(clean_rel)
        if self._on_changed:
            try:
                self._on_changed()
            except Exception:
                pass
        return True, abs_path.name

    def get_root(self) -> Path:
        return self._config.get_output_dir().resolve()

    def resolve_video_path(self, rel_path: str) -> Optional[Tuple[str, Path]]:
        clean = urllib.parse.unquote(rel_path).strip().lstrip("/").replace("\\", "/")
        if not clean or ".." in clean.split("/"):
            return None
        root = self.get_root()
        target = (root / clean).resolve()
        try:
            target.relative_to(root)
        except ValueError:
            return None
        if not target.is_file() or target.suffix.lower() not in VIDEO_EXTENSIONS:
            return None
        return clean, target

    def _get_streamer_map(self) -> Dict[str, Dict[str, Any]]:
        cfg = self._config.get_all()
        s_map: Dict[str, Dict[str, Any]] = {}
        for s in cfg.get("streamers") or []:
            if isinstance(s, dict) and s.get("id"):
                s_map[str(s["id"]).strip().lower()] = s
        return s_map

    def _build_video_entry(
        self,
        full: Path,
        root: Path,
        st: os.stat_result,
        s_map: Dict[str, Dict[str, Any]],
        prog_map: Dict[str, Dict[str, Any]],
        muted_map: Dict[str, List[List[float]]],
    ) -> Dict[str, Any]:
        fname = full.name
        rel = full.relative_to(root).as_posix()
        parts = rel.split("/")
        folder_sid = parts[0].lower() if len(parts) > 1 else ""
        stem = full.stem

        m_rec = FILENAME_REC_RE.match(stem)
        m_vod = None if m_rec else FILENAME_VOD_RE.match(stem)
        parsed_prefix = ""
        parsed_title = ""
        rec_dt: Optional[datetime.datetime] = None
        part_num: Optional[int] = None

        if m_rec:
            parsed_prefix = m_rec.group("prefix").strip().lower()
            try:
                rec_dt = datetime.datetime.strptime(
                    f"{m_rec.group('date')}{m_rec.group('time')}", "%Y%m%d%H%M%S"
                )
            except ValueError:
                pass
            if m_rec.group("part"):
                part_num = int(m_rec.group("part"))
        elif m_vod:
            parsed_prefix = m_vod.group("prefix").strip().lower()
            parsed_title = m_vod.group("title").strip()
            try:
                rec_dt = datetime.datetime.strptime(m_vod.group("date"), "%Y-%m-%d")
            except ValueError:
                pass

        sid = folder_sid or parsed_prefix or "기타"
        s_info = s_map.get(sid) or {}
        sname = str(s_info.get("name") or sid)

        cached = self.meta_cache.get_cached(rel, st.st_size, st.st_mtime_ns)
        if cached is None:
            self.meta_cache.schedule_probe(rel, full, st.st_size, st.st_mtime_ns)

        prog = prog_map.get(rel) or {}
        duration = float((cached or {}).get("duration") or prog.get("duration") or 0.0)
        position = float(prog.get("position") or 0.0)
        if duration > 0 and position > duration:
            position = max(0.0, duration - 1.0)

        sort_ts = rec_dt.timestamp() if rec_dt else st.st_mtime
        disp_date = (
            rec_dt.strftime("%Y-%m-%d")
            if rec_dt
            else datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d")
        )
        disp_time = (
            rec_dt.strftime("%H:%M")
            if (rec_dt and not m_vod)
            else ("VOD" if m_vod else datetime.datetime.fromtimestamp(st.st_mtime).strftime("%H:%M"))
        )

        if part_num is not None:
            title = f"{disp_date} {disp_time} · Part {part_num:02d}"
        elif parsed_title:
            title = parsed_title
        else:
            title = stem

        enc = urllib.parse.quote(rel, safe="/")
        return {
            "id": rel,
            "filename": fname,
            "title": title,
            "streamer_id": sid,
            "streamer_name": sname,
            "date": disp_date,
            "time": disp_time,
            "part": part_num,
            "sort_ts": sort_ts,
            "start_epoch_ms": int(rec_dt.timestamp() * 1000) if (rec_dt and m_rec) else None,
            "size_bytes": st.st_size,
            "duration": round(duration, 2),
            "position": round(position, 2),
            "updated_at": float(prog.get("updated_at") or 0.0),
            "stream_url": f"/api/stream/{enc}",
            "thumb_url": f"/api/thumb/{enc}?v={st.st_mtime_ns}",
            "preview_url": f"/api/preview/{enc}",
            "muted_ranges": muted_map.get(rel) or [],
        }

    def resolve_local_media_item(self, raw_path: str) -> Dict[str, Any]:
        """Resolve a local path or filename inside output_dir into a streamable media entry."""
        cleaned = (raw_path or "").strip()
        if cleaned.lower().startswith("file:///"):
            cleaned = cleaned[8:]
        elif cleaned.lower().startswith("file://"):
            cleaned = cleaned[7:]
        cleaned = urllib.parse.unquote(cleaned).strip()
        if not cleaned:
            return {"streamable": False, "reason": "not_found"}

        root = self.get_root()

        def _check_candidate(cand_path: Path) -> Optional[Dict[str, Any]]:
            resolved = cand_path.resolve()
            try:
                resolved.relative_to(root)
            except ValueError:
                return {"streamable": False, "reason": "outside_library"}
            if not resolved.is_file():
                return None
            if resolved.suffix.lower() not in VIDEO_EXTENSIONS:
                return {"streamable": False, "reason": "unsupported_format"}
            try:
                st = resolved.stat()
            except OSError:
                return None
            if st.st_size <= 0:
                return None
            prog_all = self.progress.get_all()
            entry = self._build_video_entry(
                resolved,
                root,
                st,
                self._get_streamer_map(),
                prog_all.get("videos") or {},
                self._load_muted_ranges(),
            )
            return {"streamable": True, "video": entry}

        cand_input = Path(cleaned)
        if cand_input.is_absolute() or bool(cand_input.drive):
            res = _check_candidate(cand_input)
            return res if res is not None else {"streamable": False, "reason": "not_found"}

        norm_slashes = cleaned.replace("\\", "/")
        if ".." in [seg for seg in norm_slashes.split("/") if seg]:
            return {"streamable": False, "reason": "outside_library"}

        rel_clean = norm_slashes
        while rel_clean.startswith("./") or rel_clean.startswith("/"):
            rel_clean = rel_clean[2:] if rel_clean.startswith("./") else rel_clean[1:]
        if not rel_clean:
            return {"streamable": False, "reason": "not_found"}

        candidates: List[Path] = [root / rel_clean]
        if rel_clean.lower().startswith("recordings/"):
            sub = rel_clean[len("recordings/"):]
            if sub:
                candidates.append(root / sub)

        if "/" not in rel_clean:
            stem = Path(rel_clean).stem
            m_rec = FILENAME_REC_RE.match(stem)
            m_vod = None if m_rec else FILENAME_VOD_RE.match(stem)
            prefix = ""
            if m_rec:
                prefix = m_rec.group("prefix").strip().lower()
            elif m_vod:
                prefix = m_vod.group("prefix").strip().lower()
            if prefix:
                candidates.append(root / prefix / rel_clean)
            if root.is_dir():
                try:
                    for child in root.iterdir():
                        if child.is_dir() and not child.name.startswith("."):
                            candidates.append(child / rel_clean)
                except OSError:
                    pass

        for cand in candidates:
            res = _check_candidate(cand)
            if res is not None:
                return res

        return {"streamable": False, "reason": "not_found"}

    def scan(self) -> Dict[str, Any]:
        root = self.get_root()
        s_map = self._get_streamer_map()

        prog_all = self.progress.get_all()
        prog_map: Dict[str, Dict[str, Any]] = prog_all.get("videos") or {}
        muted_map = self._load_muted_ranges()

        videos: List[Dict[str, Any]] = []
        if root.exists():
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = [d for d in dirnames if not d.startswith(".")]
                for fname in filenames:
                    if fname.startswith(".") or fname.endswith(".converting.mp4"):
                        continue
                    ext = Path(fname).suffix.lower()
                    if ext not in VIDEO_EXTENSIONS:
                        continue
                    full = Path(dirpath) / fname
                    try:
                        st = full.stat()
                    except OSError:
                        continue
                    if st.st_size <= 0:
                        continue
                    videos.append(self._build_video_entry(full, root, st, s_map, prog_map, muted_map))

        # Build streamer filter chips
        by_sid: Dict[str, Dict[str, Any]] = {}
        for v in videos:
            sid = v["streamer_id"]
            if sid not in by_sid:
                has_av = (AVATAR_CACHE_DIR / f"{sid}.png").is_file()
                by_sid[sid] = {
                    "id": sid,
                    "name": v["streamer_name"],
                    "avatar_url": f"/api/avatar/{urllib.parse.quote(sid)}" if has_av else "",
                    "count": 0,
                    "latest_ts": v["sort_ts"],
                }
            by_sid[sid]["count"] += 1
            by_sid[sid]["latest_ts"] = max(by_sid[sid]["latest_ts"], v["sort_ts"])

        streamers = sorted(by_sid.values(), key=lambda x: (-x["latest_ts"], x["name"].lower()))
        videos.sort(key=lambda x: (-x["sort_ts"], -(x["part"] or 0)))

        return {
            "total_videos": len(videos),
            "total_bytes": sum(v["size_bytes"] for v in videos),
            "streamers": streamers,
            "videos": videos,
            "prefs": prog_all.get("prefs") or {},
        }
