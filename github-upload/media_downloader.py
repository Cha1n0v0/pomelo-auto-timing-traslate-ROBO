"""yt-dlp based media downloading for POMELO.

The module deliberately keeps the downloader independent from Qt. CLI and GUI
workers can consume the same structured progress events and the download logic
can be tested with a fake YoutubeDL implementation.
"""

from __future__ import annotations

import os
import re
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Literal
from urllib.parse import urlparse


DownloadType = Literal["video", "audio", "video_only"]
AudioFormat = Literal["original", "mp3", "m4a", "wav", "flac", "opus"]
VideoContainer = Literal["mp4", "mkv", "webm"]
ProgressCallback = Callable[[dict[str, Any]], None]


class MediaDownloadError(RuntimeError):
    """A user-facing download failure with a safe message."""


class DownloadCancelled(MediaDownloadError):
    pass


@dataclass(frozen=True)
class DownloadRequest:
    url: str
    output_dir: Path
    download_type: DownloadType = "video"
    video_quality: str = "best"
    video_container: VideoContainer = "mp4"
    audio_format: AudioFormat = "original"
    cookie_file: Path | None = None
    proxy: str | None = None
    retries: int = 3
    continue_download: bool = True
    filename_prefix: str | None = None


@dataclass
class MediaInfo:
    id: str
    title: str
    uploader: str
    duration: float | None
    platform: str
    webpage_url: str
    formats: list[dict[str, Any]] = field(default_factory=list)
    thumbnail: str | None = None
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    @property
    def duration_text(self) -> str:
        if self.duration is None:
            return "未知"
        seconds = max(0, int(self.duration))
        return f"{seconds // 3600:02}:{seconds % 3600 // 60:02}:{seconds % 60:02}"


@dataclass
class DownloadResult:
    request: DownloadRequest
    info: MediaInfo
    files: list[Path]
    output_file: Path | None
    resumed: bool = False


class MediaDownloader:
    """Small, cancellable wrapper around the supported yt-dlp Python API."""

    def __init__(
        self,
        *,
        ydl_factory: Callable[[dict[str, Any]], Any] | None = None,
        progress: ProgressCallback | None = None,
    ) -> None:
        self._ydl_factory = ydl_factory
        self._progress = progress or (lambda _event: None)
        self._cancelled = False
        self._last_info: dict[str, Any] | None = None

    @staticmethod
    def detect_platform(url: str) -> str:
        host = (urlparse(url.strip()).hostname or "").lower().rstrip(".")
        if host == "youtu.be" or host.endswith("youtube.com") or host.endswith("youtube-nocookie.com"):
            return "youtube"
        if host == "bilibili.com" or host.endswith("bilibili.com") or host == "b23.tv":
            return "bilibili"
        return "unsupported"

    @classmethod
    def validate_url(cls, url: str) -> str:
        if cls.detect_platform(url) == "unsupported":
            raise MediaDownloadError("仅支持 YouTube 或 Bilibili 链接；请检查最终平台和链接权限。")
        if urlparse(url.strip()).scheme not in {"http", "https"}:
            raise MediaDownloadError("视频链接必须使用 http 或 https。")
        return url.strip()

    def cancel(self) -> None:
        self._cancelled = True

    @staticmethod
    def _safe_name(value: str, limit: int = 120) -> str:
        value = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", value).strip(" .")
        value = re.sub(r"\s+", " ", value)
        return value[:limit] or "pomelo-media"

    @staticmethod
    def _platform_options(request: DownloadRequest, *, quiet: bool = True) -> dict[str, Any]:
        platform = MediaDownloader.detect_platform(request.url)
        options: dict[str, Any] = {
            "quiet": quiet,
            "no_warnings": quiet,
            "noplaylist": True,
            "retries": max(0, request.retries),
            "fragment_retries": max(0, request.retries),
            "continuedl": request.continue_download,
            "overwrites": False,
        }
        if request.cookie_file:
            options["cookiefile"] = str(request.cookie_file)
        # Bilibili must remain direct unless the caller explicitly overrides it.
        if platform == "bilibili":
            options["proxy"] = "" if request.proxy is None else request.proxy
        elif request.proxy is not None:
            options["proxy"] = request.proxy
        return options

    def _make_ydl(self, options: dict[str, Any]) -> Any:
        if self._ydl_factory:
            return self._ydl_factory(options)
        try:
            import yt_dlp
        except ImportError as error:
            raise MediaDownloadError("未安装 yt-dlp。请先安装 requirements.txt 中的依赖。") from error
        return yt_dlp.YoutubeDL(options)

    def get_info(self, request: DownloadRequest) -> MediaInfo:
        self.validate_url(request.url)
        options = self._platform_options(request)
        options["skip_download"] = True
        try:
            with self._make_ydl(options) as ydl:
                raw = ydl.extract_info(request.url, download=False)
        except Exception as error:
            raise MediaDownloadError(self._friendly_error(error)) from error
        if not isinstance(raw, dict):
            raise MediaDownloadError("无法读取视频信息。")
        resolved_platform = self.detect_platform(str(raw.get("webpage_url") or request.url))
        requested_platform = self.detect_platform(request.url)
        if resolved_platform == "unsupported" or resolved_platform != requested_platform:
            raise MediaDownloadError("短链接跳转后的目标平台与原链接不一致，已停止请求。")
        self._last_info = raw
        return MediaInfo(
            id=str(raw.get("id") or "unknown"),
            title=str(raw.get("title") or "未命名视频"),
            uploader=str(raw.get("uploader") or raw.get("channel") or "未知作者"),
            duration=float(raw["duration"]) if raw.get("duration") is not None else None,
            platform=resolved_platform,
            webpage_url=str(raw.get("webpage_url") or request.url),
            formats=list(raw.get("formats") or []),
            thumbnail=str(raw.get("thumbnail")) if raw.get("thumbnail") else None,
            raw=raw,
        )

    @staticmethod
    def available_video_heights(info: MediaInfo) -> list[int]:
        values = {
            int(item["height"])
            for item in info.formats
            if item.get("vcodec") not in (None, "none") and item.get("height")
        }
        return sorted(values, reverse=True)

    @staticmethod
    def _format_selector(request: DownloadRequest) -> str:
        quality = request.video_quality.lower()
        quality_value = quality.rstrip("p")
        height = int(quality_value) if quality_value.isdigit() else None
        if request.download_type == "audio":
            return "bestaudio/best"
        if request.download_type == "video_only":
            return f"bestvideo[height<={height}]" if height else "bestvideo"
        video = f"bestvideo[height<={height}]" if height else "bestvideo"
        if request.video_container == "mp4":
            bounded_combined = f"best[height<={height}]" if height else "best"
            return f"{video}[ext=mp4]+bestaudio[ext=m4a]/{video}+bestaudio/{bounded_combined}[ext=mp4]"
        bounded_combined = f"best[height<={height}]" if height else "best"
        return f"{video}+bestaudio/{bounded_combined}"

    def _progress_hook(self, item: dict[str, Any]) -> None:
        if self._cancelled:
            raise DownloadCancelled("用户主动取消下载。")
        status = str(item.get("status", ""))
        downloaded = int(item.get("downloaded_bytes") or 0)
        total = item.get("total_bytes") or item.get("total_bytes_estimate")
        total_int = int(total) if total else 0
        event: dict[str, Any] = {
            "phase": "download",
            "status": "running" if status != "finished" else "success",
            "downloaded_bytes": downloaded,
            "total_bytes": total_int,
            "speed": item.get("speed"),
            "eta": item.get("eta"),
            "filename": os.path.basename(str(item.get("filename") or "")),
            "stream": "audio" if item.get("info_dict", {}).get("vcodec") == "none" else "video",
        }
        if total_int:
            event["percent"] = min(100.0, downloaded / total_int * 100)
        elif status != "finished":
            event["indeterminate"] = True
        self._progress(event)

    def download(self, request: DownloadRequest, info: MediaInfo | None = None) -> DownloadResult:
        self.validate_url(request.url)
        if request.output_dir.exists() and not os.access(request.output_dir, os.W_OK):
            raise MediaDownloadError("输出目录不可写。")
        request.output_dir.mkdir(parents=True, exist_ok=True)
        info = info or self.get_info(request)
        if request.download_type == "video" and request.video_container not in {"mp4", "mkv", "webm"}:
            raise MediaDownloadError("所选视频容器不可用。")
        if request.download_type == "audio" and request.audio_format not in {"original", "mp3", "m4a", "wav", "flac", "opus"}:
            raise MediaDownloadError("所选音频格式不可用。")
        base = self._safe_name(f"{request.filename_prefix or info.title}_{info.id}")
        existing = sorted(path for path in request.output_dir.glob(f"{base}.*") if path.is_file() and not path.name.endswith((".part", ".ytdl")))
        if existing:
            index = 1
            original_base = base
            while list(request.output_dir.glob(f"{base}.*")):
                base = f"{original_base} ({index})"
                index += 1
        options = self._platform_options(request, quiet=True)
        options.update({
            "skip_download": False,
            "format": self._format_selector(request),
            "outtmpl": str(request.output_dir / f"{base}.%(ext)s"),
            "progress_hooks": [self._progress_hook],
            "postprocessor_hooks": [self._postprocessor_hook],
            "writethumbnail": False,
            "noplaylist": True,
        })
        if request.download_type == "video":
            options["merge_output_format"] = request.video_container
        if request.download_type == "video_only":
            options["postprocessors"] = [{
                "key": "FFmpegVideoRemuxer",
                "preferedformat": request.video_container,
            }]
        if request.download_type == "audio" and request.audio_format != "original":
            options["postprocessors"] = [{"key": "FFmpegExtractAudio", "preferredcodec": request.audio_format}]
        self._progress({"phase": "download", "status": "running", "indeterminate": True})
        try:
            with self._make_ydl(options) as ydl:
                ydl.download([request.url])
        except DownloadCancelled:
            self._progress({"phase": "cancelled", "status": "cancelled"})
            raise
        except Exception as error:
            message = self._friendly_error(error)
            self._progress({"phase": "failed", "status": "failed", "message": message})
            raise MediaDownloadError(message) from error
        files = sorted(
            path for path in request.output_dir.glob(f"{base}.*")
            if path.is_file() and not path.name.endswith((".part", ".ytdl"))
        )
        if not files:
            raise MediaDownloadError("下载结束，但未找到有效输出文件。")
        result = DownloadResult(request, info, files, files[0])
        self._progress({"phase": "complete", "status": "success", "percent": 100, "output": str(files[0])})
        return result

    def _postprocessor_hook(self, item: dict[str, Any]) -> None:
        if self._cancelled:
            raise DownloadCancelled("用户主动取消下载。")
        self._progress({"phase": "merge", "status": "running", "postprocessor": item.get("postprocessor", "FFmpeg")})

    @staticmethod
    def _friendly_error(error: BaseException) -> str:
        message = str(error)
        lowered = message.lower()
        if "403" in lowered:
            return "HTTP 403：平台拒绝访问，请检查 Cookie、登录权限或网络设置。"
        if "412" in lowered:
            return "HTTP 412：请求条件不满足，请稍后重试或检查网络。"
        if "429" in lowered:
            return "HTTP 429：请求过于频繁，已停止重试，请稍后再试。"
        if "567" in lowered:
            return "HTTP 567：Bilibili 代理链路异常；已默认使用直连，请检查代理设置。"
        if "ffmpeg" in lowered:
            return "FFmpeg 未找到或音视频合并失败，请安装 FFmpeg 并加入 PATH。"
        if "sign in" in lowered or "login" in lowered or "cookie" in lowered:
            return "Cookie 认证失败或视频需要登录；请为对应平台导入有效 Cookie。"
        if "not available" in lowered or "private" in lowered:
            return "视频不可用或当前账号没有访问权限。"
        if "timed out" in lowered or "timeout" in lowered:
            return "网络连接超时，请检查网络设置后重试。"
        safe_message = re.sub(r"https?://\S+", "[媒体链接已隐藏]", message)
        safe_message = re.sub(r"(?i)(cookie|authorization|proxy-password)\s*[:=]\s*\S+", r"\1=[已隐藏]", safe_message)
        return f"下载失败：{safe_message[:300]}"


def disk_space_ok(path: Path, required_bytes: int = 0) -> bool:
    """Return whether the target volume has enough space for a known estimate."""
    try:
        return shutil.disk_usage(path).free >= required_bytes
    except OSError:
        return False
