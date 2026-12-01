"""Compatibility exports for the local media streaming service."""

from .media_common import (
    DEFAULT_MEDIA_HOST,
    DEFAULT_MEDIA_PORT,
    HOTSPOT_FIXED_IP,
    MEDIA_CACHE_DIR,
    MEDIA_WEB_DIR,
    MUTED_RANGES_FILE,
    PROGRESS_FILE,
    STREAM_CHUNK_SIZE,
    VIDEO_EXTENSIONS,
)
from .media_http import ManagedMediaServer, _make_media_handler
from .media_library import MediaLibraryProvider, _parse_range_header
from .media_state import (
    MetadataAndThumbCache,
    ProgressStore,
    _FFMPEG_DURATION_RE,
    _FFMPEG_VIDEO_RES_RE,
)

__all__ = [
    "DEFAULT_MEDIA_HOST",
    "DEFAULT_MEDIA_PORT",
    "HOTSPOT_FIXED_IP",
    "MEDIA_CACHE_DIR",
    "MEDIA_WEB_DIR",
    "MUTED_RANGES_FILE",
    "PROGRESS_FILE",
    "STREAM_CHUNK_SIZE",
    "VIDEO_EXTENSIONS",
    "ManagedMediaServer",
    "MediaLibraryProvider",
    "MetadataAndThumbCache",
    "ProgressStore",
    "_make_media_handler",
    "_parse_range_header",
    "_FFMPEG_DURATION_RE",
    "_FFMPEG_VIDEO_RES_RE",
]
