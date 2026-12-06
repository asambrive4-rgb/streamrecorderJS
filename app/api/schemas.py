# -*- coding: utf-8 -*-
"""Pydantic v2 request and response schemas for Main and Media FastAPI apps."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class OkResponse(BaseModel):
    ok: bool = True


class ErrorResponse(BaseModel):
    error: str


# ---------------------------------------------------------------------------
# System / Settings / Media Server
# ---------------------------------------------------------------------------
class ActiveWorkSummary(BaseModel):
    recording_count: int = 0
    vod_active_count: int = 0
    patreon_active_count: int = 0
    is_converting: bool = False
    has_active_work: bool = False


class HealthResponse(ActiveWorkSummary):
    ok: bool = True
    app: str = "streamrecorderJS-unified"
    ffmpeg_ready: bool = False
    streamlink_ready: bool = False


class DiskSpaceInfo(BaseModel):
    model_config = ConfigDict(extra="allow")

    path: str = ""
    total_gb: float = 0.0
    used_gb: float = 0.0
    free_gb: float = 0.0
    free_percent: float = 0.0
    ok: bool = True


class ToolsStatus(BaseModel):
    streamlink: Optional[str] = None
    ffmpeg: Optional[str] = None
    ffprobe: Optional[str] = None
    yt_dlp: Optional[str] = None


class MediaServerStatus(BaseModel):
    running: bool
    port: int
    pc_url: str
    hotspot_url: str
    primary_url: str
    autostart: bool


class StreamerProfileModel(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str
    name: str
    color: str = "#6B8EF2"
    avatar_url: str = ""
    last_broadcast_at: str = ""
    is_live: Optional[bool] = None
    stream_title: Optional[str] = None
    game_name: Optional[str] = None
    viewer_count: Optional[int] = None


class ConfigDataModel(BaseModel):
    model_config = ConfigDict(extra="allow")

    streamer_id: str = ""
    streamers: List[Dict[str, Any]] = Field(default_factory=list)
    quality: str = "best"
    segment_duration: str = "01:00:00"
    file_ext: str = "ts"
    output_dir: str = ""
    use_streamer_subfolder: bool = True
    use_adblock_proxy: bool = True
    proxy_urls: str = ""
    auto_convert_mp4: bool = True
    converter_delete_original: bool = False
    vod_max_concurrent: int = 1
    vod_auto_unmute: bool = True
    vod_auto_enqueue: bool = True
    patreon_output_dir: str = ""
    patreon_include_embeds: bool = True
    patreon_skip_duplicates: bool = True
    patreon_auto_enqueue: bool = True
    patreon_concurrent_fragments: int = 8
    watchlist_auto_add_on_paste: bool = True
    media_server_autostart: bool = False
    theme_mode: str = "Dark"


class SettingsUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    output_dir: Optional[str] = None
    patreon_output_dir: Optional[str] = None
    use_streamer_subfolder: Optional[bool] = None
    use_adblock_proxy: Optional[bool] = None
    proxy_urls: Optional[str] = None
    auto_convert_mp4: Optional[bool] = None
    converter_delete_original: Optional[bool] = None
    quality: Optional[str] = None
    segment_duration: Optional[str] = None
    vod_max_concurrent: Optional[int] = None
    vod_auto_unmute: Optional[bool] = None
    vod_auto_enqueue: Optional[bool] = None
    patreon_include_embeds: Optional[bool] = None
    patreon_skip_duplicates: Optional[bool] = None
    patreon_auto_enqueue: Optional[bool] = None
    patreon_concurrent_fragments: Optional[int] = None
    watchlist_auto_add_on_paste: Optional[bool] = None
    media_server_autostart: Optional[bool] = None
    theme_mode: Optional[str] = None


class SettingsUpdateResponse(BaseModel):
    config: Dict[str, Any]
    disk: Dict[str, Any]
    patreon_disk: Dict[str, Any]


class BrowseFolderResponse(BaseModel):
    selected: bool
    output_dir: Optional[str] = None
    disk: Optional[Dict[str, Any]] = None


class BrowsePatreonFolderResponse(BaseModel):
    selected: bool
    patreon_output_dir: Optional[str] = None
    patreon_disk: Optional[Dict[str, Any]] = None


class MediaServerStartRequest(BaseModel):
    port: Optional[int] = None


class MediaServerAutostartRequest(BaseModel):
    enabled: bool = False


class ShutdownRequest(BaseModel):
    force: bool = False
    auto_stop_recordings: bool = False


class ShutdownResponse(BaseModel):
    ok: bool = True
    message: str
    stopped_recordings: int = 0


class RestartRequest(BaseModel):
    force: bool = False
    auto_stop_recordings: bool = False
    resume_recordings: bool = False


class RestartResponse(BaseModel):
    ok: bool = True
    message: str
    stopped_recordings: int = 0
    resume_streamers: List[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Live Streamers & Recording
# ---------------------------------------------------------------------------
class StreamerCreateRequest(BaseModel):
    id: str = ""
    name: str = ""
    color: str = ""


class StreamerUpdateRequest(BaseModel):
    name: Optional[str] = None
    color: Optional[str] = None


class StreamerSelectRequest(BaseModel):
    id: str = ""


class RecordingTargetRequest(BaseModel):
    streamer_id: Optional[str] = None


class StreamerResponse(BaseModel):
    streamer: Dict[str, Any]


class SelectStreamerResponse(BaseModel):
    selected_streamer_id: str


class RecordingStartResponse(BaseModel):
    session: Dict[str, Any]


class RecordingSplitResponse(BaseModel):
    ok: bool
    message: str


# ---------------------------------------------------------------------------
# VOD Recovery
# ---------------------------------------------------------------------------
class VodAnalyzeRequest(BaseModel):
    text: str = ""
    auto_enqueue: bool = True


class VodDownloadEnqueueRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    card_key: Optional[str] = None
    streamer_login: Optional[str] = None
    streamer_display_name: Optional[str] = None
    title: Optional[str] = None
    started_at: Optional[str] = None
    duration_seconds: Optional[int] = None
    quality_id: Optional[str] = None
    quality_label: Optional[str] = None
    m3u8_url: Optional[str] = None
    unmuted_m3u8_url: Optional[str] = None
    auto_unmute: Optional[bool] = None
    is_muted_source: Optional[bool] = None


class VodJobResponse(BaseModel):
    job: Dict[str, Any]


class VodClearFinishedResponse(BaseModel):
    ok: bool = True
    removed: int


class OpenFolderResponse(BaseModel):
    ok: bool
    path: str


# ---------------------------------------------------------------------------
# Patreon Downloader
# ---------------------------------------------------------------------------
class PatreonCookieRequest(BaseModel):
    cookie: str = ""


class PatreonAuthResponse(BaseModel):
    auth: Dict[str, Any]


class PatreonEnqueueRequest(BaseModel):
    text: str = ""
    skip_duplicates: Optional[bool] = None
    include_embeds: Optional[bool] = None


class PatreonDirectEnqueueRequest(BaseModel):
    url: str = ""
    referer: str = "https://www.patreon.com/"
    title: str = ""
    creator_name: str = ""
    page_url: str = ""
    skip_duplicates: Optional[bool] = None


class PatreonClearFinishedResponse(BaseModel):
    removed: int


class PatreonOpenCreatorFolderRequest(BaseModel):
    folder: str = ""


class PatreonJobResponse(BaseModel):
    job: Dict[str, Any]


# ---------------------------------------------------------------------------
# Library & Converter
# ---------------------------------------------------------------------------
class MainLibraryResponse(BaseModel):
    library: Dict[str, Any]
    converter: Dict[str, Any]
    disk: Dict[str, Any]


class ConvertRequest(BaseModel):
    mode: Literal["selected", "all"] | str = "selected"
    streamer_id: str = ""
    rel_paths: List[str] = Field(default_factory=list)
    force_overwrite: bool = False


class ConvertResponse(BaseModel):
    added: int
    message: str


class FileOpenFolderRequest(BaseModel):
    rel_path: str = ""
    streamer_id: str = ""


class FileOpenExternalRequest(BaseModel):
    rel_path: str = ""


class DeleteLibraryFileResponse(BaseModel):
    ok: bool
    message: str
    error: str = ""


# ---------------------------------------------------------------------------
# Watchlist (Shared between Main & Media)
# ---------------------------------------------------------------------------
class WatchlistItemModel(BaseModel):
    id: str
    url: str
    title: str
    platform: Literal["youtube", "patreon", "streamrecorderJS", "other"] | str
    channel: str = ""
    folderId: str = ""
    memo: str = ""
    thumbnail: str = ""
    isLocal: bool = False
    isPlaylist: bool = False
    order: int = 0
    createdAt: int = 0


class WatchlistFolderModel(BaseModel):
    id: str
    name: str
    color: str


class WatchlistSettingsModel(BaseModel):
    view: str = "list"
    sort: str = "manual"
    auto_add_on_paste: bool = True


class WatchlistStateResponse(BaseModel):
    items: List[WatchlistItemModel]
    folders: List[WatchlistFolderModel]
    streamers: List[str]
    settings: WatchlistSettingsModel


class WatchlistItemCreateEntry(BaseModel):
    url: str = ""
    title: str = ""
    channel: str = ""
    platform: str = "auto"
    folderId: str = ""
    memo: str = ""
    thumbnail: str = ""


class WatchlistItemCreateRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    url: Optional[str] = None
    title: Optional[str] = None
    channel: Optional[str] = None
    platform: Optional[str] = "auto"
    folderId: Optional[str] = None
    memo: Optional[str] = None
    thumbnail: Optional[str] = None
    items: Optional[List[Dict[str, Any]]] = None


class WatchlistItemReorderRequest(BaseModel):
    source_id: str = ""
    target_id: str = ""
    insert_before: bool = True


class WatchlistItemRestoreRequest(BaseModel):
    item: Optional[Dict[str, Any]] = None
    index: Any = 0


class WatchlistMetadataRequest(BaseModel):
    url: str = ""
    platform: str = "auto"


class WatchlistFolderCreateRequest(BaseModel):
    name: str = ""
    color: str = "#3b82f6"


class WatchlistFolderUpdateRequest(BaseModel):
    name: str = ""
    color: Optional[str] = None


class WatchlistStreamerCreateRequest(BaseModel):
    name: str = ""


class WatchlistStreamerRenameRequest(BaseModel):
    old_name: str = ""
    new_name: str = ""


class WatchlistImportRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    data: Optional[Dict[str, Any]] = None
    mode: str = "replace"


class WatchlistOpenLocalRequest(BaseModel):
    path: str = ""


# ---------------------------------------------------------------------------
# Snapshot & Media Server
# ---------------------------------------------------------------------------
class UnifiedStateSnapshot(BaseModel):
    model_config = ConfigDict(extra="allow")

    app: str = "streamrecorderJS-unified"
    config: Dict[str, Any]
    selected_streamer_id: str
    streamers: List[Dict[str, Any]]
    recordings: List[Dict[str, Any]]
    logs: List[Dict[str, Any]]
    converter: Dict[str, Any]
    vod_cards: List[Dict[str, Any]]
    vod_jobs: List[Dict[str, Any]]
    patreon_auth: Dict[str, Any]
    patreon_jobs: List[Dict[str, Any]]
    patreon_creators: List[Dict[str, Any]]
    patreon_disk: Dict[str, Any]
    watchlist: WatchlistStateResponse
    media_server: MediaServerStatus
    recorder_server: Dict[str, str]
    disk: Dict[str, Any]
    tools: ToolsStatus


class MediaPingResponse(BaseModel):
    ok: bool = True
    app: str = "streamrecorderJS-media"


class MediaLibraryResponse(BaseModel):
    total_videos: int
    total_bytes: int
    streamers: List[Dict[str, Any]]
    videos: List[Dict[str, Any]]
    prefs: Dict[str, Any]


class MediaProgressRequest(BaseModel):
    id: str = ""
    position: Any = 0.0
    duration: Any = None


class MediaProgressResponse(BaseModel):
    ok: bool = True
    progress: Dict[str, Any]


class MediaPrefsRequest(BaseModel):
    model_config = ConfigDict(extra="allow")

    playbackRate: Optional[float] = None
    volume: Optional[float] = None
    autoPlayNext: Optional[bool] = None


class MediaPrefsResponse(BaseModel):
    ok: bool = True
    prefs: Dict[str, Any]


class MediaDeleteRequest(BaseModel):
    id: str = ""


class MediaDeleteResponse(BaseModel):
    ok: bool = True
    deleted: str


class WatchlistResolveMediaResponse(BaseModel):
    streamable: bool
    video: Optional[Dict[str, Any]] = None
    reason: Optional[str] = None
