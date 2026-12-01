"""FFmpeg/FFprobe based audio extraction, isolated from the subtitle path."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator


class AudioToolError(RuntimeError):
    pass


@dataclass(frozen=True)
class AudioMetadata:
    duration_ms: int
    sample_rate: int | None = None
    channels: int | None = None


def check_audio_tools() -> tuple[str, str]:
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        raise AudioToolError("ASR 需要 FFmpeg 和 FFprobe，请安装并加入 PATH；原有字幕功能不受影响。")
    return ffmpeg, ffprobe


def probe_audio(path: Path, ffprobe: str | None = None) -> AudioMetadata:
    _, detected_probe = check_audio_tools() if ffprobe is None else (None, ffprobe)
    command = [detected_probe, "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)]
    try:
        result = subprocess.run(command, capture_output=True, check=True, text=True, encoding="utf-8")
        payload = json.loads(result.stdout)
        duration = float((payload.get("format") or {}).get("duration") or 0)
        stream = next((item for item in payload.get("streams", []) if item.get("codec_type") == "audio"), {})
        return AudioMetadata(round(duration * 1000), int(stream["sample_rate"]) if stream.get("sample_rate") else None, int(stream["channels"]) if stream.get("channels") else None)
    except (OSError, subprocess.CalledProcessError, ValueError, KeyError, json.JSONDecodeError) as error:
        raise AudioToolError(f"FFprobe 无法读取音频信息：{error}") from error


def normalize_audio(source: Path, destination: Path, ffmpeg: str | None = None) -> Path:
    detected_ffmpeg = ffmpeg or check_audio_tools()[0]
    destination.parent.mkdir(parents=True, exist_ok=True)
    command = [detected_ffmpeg, "-y", "-i", str(source), "-vn", "-acodec", "pcm_s16le", "-ar", "16000", "-ac", "1", str(destination)]
    try:
        result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if result.returncode != 0:
            raise AudioToolError(f"FFmpeg 返回码 {result.returncode}：{result.stderr[-500:]}")
    except (OSError, subprocess.CalledProcessError) as error:
        raise AudioToolError(f"FFmpeg 音频标准化失败：{error}") from error
    return destination


@contextmanager
def audio_workdir(keep: bool = False) -> Iterator[Path]:
    root = os.getenv("POMELO_ASR_TEMP_DIR")
    directory = Path(tempfile.mkdtemp(prefix="pomelo-asr-", dir=root or None))
    try:
        yield directory
    finally:
        if not keep:
            shutil.rmtree(directory, ignore_errors=True)
