"""Shared constants for the local media server."""

from .config import PROJECT_ROOT
from .utils import DEFAULT_MUTED_RANGES_FILE

MEDIA_CACHE_DIR = PROJECT_ROOT / ".media_cache"
PROGRESS_FILE = PROJECT_ROOT / "media_progress.json"
MUTED_RANGES_FILE = DEFAULT_MUTED_RANGES_FILE
MEDIA_WEB_DIR = PROJECT_ROOT / "frontend" / "dist" / "media"

DEFAULT_MEDIA_HOST = "0.0.0.0"
DEFAULT_MEDIA_PORT = 8766
HOTSPOT_FIXED_IP = "192.168.137.1"
VIDEO_EXTENSIONS = {".mp4", ".m4v", ".webm", ".mov"}
STREAM_CHUNK_SIZE = 256 * 1024
