"""DeepSeek official ASR client.

The ASR endpoint is intentionally kept separate from the text translation
client.  This module has no dependency on OpenAI chat completions and is easy
to replace with another cloud or local recognizer later.
"""

from __future__ import annotations

import json
import mimetypes
import os
import time
import uuid
import urllib.error
import urllib.request
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from api_config import load_api_config


ASR_ENDPOINT = "https://api.deepseek.com/v1/tools/asr"
ASR_CONFIG_VERSION = "deepseek-asr-v1"
MAX_FILE_BYTES = 8 * 1024 * 1024
MAX_DURATION_MS = 120_000


class AsrError(RuntimeError):
    """Base error that is safe to show in the GUI."""


class AsrPermanentError(AsrError):
    """Authentication, balance, or invalid request error."""


class AsrRetryableError(AsrError):
    """Temporary service or network error after retries are exhausted."""


@dataclass(frozen=True)
class AsrResult:
    request_id: str
    text: str
    duration_ms: int


def _multipart(field: str, path: Path) -> tuple[bytes, str]:
    boundary = f"----POMELO{uuid.uuid4().hex}"
    data = path.read_bytes()
    filename = path.name.replace('"', "_")
    mime = mimetypes.guess_type(path.name)[0] or "audio/wav"
    body = (
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field}\"; "
        f"filename=\"{filename}\"\r\nContent-Type: {mime}\r\n\r\n"
    ).encode() + data + f"\r\n--{boundary}--\r\n".encode()
    return body, f"multipart/form-data; boundary={boundary}"


def _duration_from_wav(path: Path) -> int | None:
    try:
        with wave.open(str(path), "rb") as audio:
            rate = audio.getframerate()
            return round(audio.getnframes() * 1000 / rate) if rate else None
    except (OSError, wave.Error):
        return None


class DeepSeekAsrClient:
    def __init__(
        self,
        api_key: str | None = None,
        endpoint: str = ASR_ENDPOINT,
        timeout: tuple[float, float] = (15.0, 120.0),
        max_retries: int = 3,
        sleep: Callable[[float], None] = time.sleep,
        proxy: str | None = None,
    ) -> None:
        self.api_key = api_key or load_api_config().api_key
        self.endpoint = endpoint
        self.timeout = timeout
        self.max_retries = max(1, max_retries)
        self.sleep = sleep
        self.proxy = proxy

    def recognize(self, audio_path: Path) -> AsrResult:
        if not self.api_key:
            raise AsrPermanentError("未找到 DEEPSEEK_API_KEY，请在 API 设置中配置 DeepSeek API Key。")
        if not audio_path.is_file():
            raise AsrPermanentError(f"找不到音频片段：{audio_path}")
        size = audio_path.stat().st_size
        if size > MAX_FILE_BYTES:
            raise AsrPermanentError("音频片段超过 DeepSeek ASR 的 8 MiB 限制。")
        duration = _duration_from_wav(audio_path)
        if duration is not None and duration > MAX_DURATION_MS:
            raise AsrPermanentError("音频片段超过 DeepSeek ASR 的 120 秒限制。")
        body, content_type = _multipart("file", audio_path)
        request = urllib.request.Request(
            self.endpoint,
            data=body,
            method="POST",
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": content_type},
        )
        last: Exception | None = None
        for attempt in range(self.max_retries):
            try:
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({"http": self.proxy, "https": self.proxy})) if self.proxy else None
                response_context = opener.open(request, timeout=max(self.timeout)) if opener else urllib.request.urlopen(request, timeout=max(self.timeout))
                with response_context as response:
                    status = int(response.status)
                    payload = json.loads(response.read().decode("utf-8"))
                if status >= 400:
                    raise urllib.error.HTTPError(self.endpoint, status, "ASR request failed", {}, None)
                return self._parse(payload)
            except urllib.error.HTTPError as error:
                print(f"DIAG api_http_status={error.code}")
                if error.code in {401, 402, 403}:
                    raise AsrPermanentError("DeepSeek API Key 无效、余额不足或没有 ASR 权限。") from error
                if error.code not in {408, 409, 425, 429} and error.code < 500:
                    raise AsrPermanentError(f"DeepSeek ASR 请求被拒绝（HTTP {error.code}）。") from error
                last = error
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as error:
                last = error
            if attempt + 1 < self.max_retries:
                self.sleep(2 ** attempt)
        raise AsrRetryableError(f"DeepSeek ASR 请求失败，已重试 {self.max_retries} 次：{last}") from last

    @staticmethod
    def _parse(payload: object) -> AsrResult:
        if not isinstance(payload, dict):
            raise AsrError("DeepSeek ASR 返回格式错误：不是 JSON 对象。")
        request_id = payload.get("request_id")
        text = payload.get("text")
        duration_ms = payload.get("duration_ms")
        if not isinstance(request_id, str) or not request_id.strip():
            raise AsrError("DeepSeek ASR 返回格式错误：缺少 request_id。")
        if not isinstance(text, str):
            raise AsrError("DeepSeek ASR 返回格式错误：缺少 text。")
        if not isinstance(duration_ms, int) or duration_ms < 0:
            raise AsrError("DeepSeek ASR 返回格式错误：duration_ms 无效。")
        return AsrResult(request_id.strip(), text.strip(), duration_ms)
