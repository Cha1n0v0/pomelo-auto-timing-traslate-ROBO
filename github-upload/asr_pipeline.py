"""End-to-end ASR orchestration with per-segment cache and resumability."""

from __future__ import annotations

import hashlib
import json
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from asr import ASR_CONFIG_VERSION, AsrResult, DeepSeekAsrClient
from audio_extractor import audio_workdir, check_audio_tools, normalize_audio, probe_audio
from audio_segmenter import Segment, SegmentSettings, segment_wav
from translator import TranslationStats, parse_srt, translate_srt


class AsrPipelineError(RuntimeError):
    pass


@dataclass(frozen=True)
class AsrJob:
    source: Path | str
    output_dir: Path
    target_language: str = "zh-CN"
    translate: bool = False
    preview_seconds: int | None = None
    concurrency: int = 3
    keep_temp: bool = False
    cache_dir: Path | None = None
    segment_settings: SegmentSettings = SegmentSettings()
    youtube_cookie: Path | None = None
    bilibili_cookie: Path | None = None
    proxy: str | None = None


@dataclass(frozen=True)
class AsrJobResult:
    original_srt: Path
    translated_srt: Path | None
    total_segments: int
    completed_segments: int
    uploaded_duration_ms: int
    translation_stats: TranslationStats


def _srt_time(ms: int) -> str:
    ms = max(0, int(ms))
    h, rest = divmod(ms, 3_600_000)
    m, rest = divmod(rest, 60_000)
    s, milli = divmod(rest, 1000)
    return f"{h:02}:{m:02}:{s:02},{milli:03}"


def _write_srt(rows: list[tuple[int, int, str]]) -> str:
    blocks = [f"{i}\n{_srt_time(start)} --> {_srt_time(end)}\n{text.strip()}" for i, (start, end, text) in enumerate(rows, 1) if text.strip()]
    return "\n\n".join(blocks) + ("\n" if blocks else "")


class AsrPipeline:
    def __init__(self, client: DeepSeekAsrClient | None = None, sleep_log: Callable[[str], None] | None = None) -> None:
        self.client = client or DeepSeekAsrClient()
        self.log = sleep_log or print
        self.cancel_event = threading.Event()

    def cancel(self) -> None:
        self.cancel_event.set()

    def run(self, job: AsrJob, progress: Callable[[dict[str, object]], None] | None = None) -> AsrJobResult:
        check_audio_tools()
        if isinstance(self.client, DeepSeekAsrClient):
            self.client.proxy = job.proxy
        source, title, video_id, downloaded_dir = self._prepare_source(job)
        try:
            with audio_workdir(job.keep_temp) as workdir:
                wav = normalize_audio(source, workdir / "normalized.wav")
                metadata = probe_audio(wav)
                if job.preview_seconds:
                    preview_ms = max(1, job.preview_seconds) * 1000
                    if metadata.duration_ms > preview_ms:
                        self.log(f"ASR 预览模式：仅处理前 {job.preview_seconds} 秒。")
                        import subprocess
                        preview = workdir / "preview.wav"
                        subprocess.run([shutil.which("ffmpeg") or "ffmpeg", "-y", "-i", str(wav), "-t", str(job.preview_seconds), "-acodec", "pcm_s16le", "-ar", "16000", "-ac", "1", str(preview)], check=True, capture_output=True)
                        wav = preview
                segments = segment_wav(wav, job.segment_settings)
                if not segments:
                    raise AsrPipelineError("未检测到可识别的语音片段。")
                cache_dir = job.cache_dir or (job.output_dir / ".asr_cache")
                cache_dir.mkdir(parents=True, exist_ok=True)
                source_hash = hashlib.sha256(wav.read_bytes()).hexdigest()
                rows, completed = self._recognize_segments(wav, segments, source_hash, cache_dir, max(1, job.concurrency), progress)
                if completed != len(segments):
                    raise AsrPipelineError("ASR 未完成，缺失片段不会被标记为完整识别结果。")
                rows.sort(key=lambda row: row[0])
                job.output_dir.mkdir(parents=True, exist_ok=True)
                stem = f"{_safe(title)}_{_safe(video_id)}_asr"
                original = job.output_dir / f"{stem}.srt"
                original.write_text(_write_srt(rows), encoding="utf-8")
                translated_path: Path | None = None
                stats = TranslationStats()
                if job.translate:
                    original_content = _write_srt(rows)
                    def report_translation(done: int, total: int, batch: int, translation_stats: TranslationStats) -> None:
                        if progress:
                            progress({
                                "phase": "translation",
                                "status": "running",
                                "done": done,
                                "total": total,
                                "percent": done / total * 100 if total else 100,
                                "batch": batch,
                                "input_tokens": translation_stats.input_tokens,
                                "output_tokens": translation_stats.output_tokens,
                                "total_tokens": translation_stats.total_tokens,
                            })

                    translated, stats = translate_srt(original_content, job.target_language, 30, None, job.output_dir, progress=report_translation)
                    translated_path = job.output_dir / f"{stem}_zh-CN.srt" if job.target_language == "zh-CN" else job.output_dir / f"{stem}_{_safe(job.target_language)}.srt"
                    translated_entries = parse_srt(translated)
                    original_entries = parse_srt(original_content)
                    if len(translated_entries) != len(original_entries):
                        raise AsrPipelineError("翻译结果与 ASR 片段数量不一致，未生成双语字幕。")
                    bilingual = "\n\n".join(f"{index}\n{source.start} --> {source.end}\n{translated_entry.text}\n{source.text}" for index, (source, translated_entry) in enumerate(zip(original_entries, translated_entries), 1)) + "\n"
                    translated_path.write_text(bilingual, encoding="utf-8")
                return AsrJobResult(original, translated_path, len(segments), completed, sum(end - start for start, end, _ in rows), stats)
        finally:
            if downloaded_dir is not None and not job.keep_temp:
                shutil.rmtree(downloaded_dir, ignore_errors=True)

    def _recognize_segments(self, wav: Path, segments: list[Segment], source_hash: str, cache_dir: Path, concurrency: int, progress: Callable[[dict[str, object]], None] | None) -> tuple[list[tuple[int, int, str]], int]:
        import subprocess
        results: list[tuple[int, int, str]] = []
        lock = threading.Lock()

        def one(segment: Segment) -> tuple[int, int, str]:
            key = hashlib.sha256(f"{source_hash}:{segment.start_ms}:{segment.end_ms}:{ASR_CONFIG_VERSION}".encode()).hexdigest()
            cache = cache_dir / f"{key}.json"
            if cache.exists():
                payload = json.loads(cache.read_text(encoding="utf-8"))
                if isinstance(payload.get("text"), str) and payload.get("start_ms") == segment.start_ms and payload.get("end_ms") == segment.end_ms:
                    return segment.start_ms, segment.end_ms, payload["text"]
            if self.cancel_event.is_set():
                raise AsrPipelineError("任务已取消。")
            part = cache_dir / f"{key}.wav"
            subprocess.run([shutil.which("ffmpeg") or "ffmpeg", "-y", "-i", str(wav), "-ss", f"{segment.start_ms / 1000:.3f}", "-to", f"{segment.end_ms / 1000:.3f}", "-acodec", "pcm_s16le", "-ar", "16000", "-ac", "1", str(part)], check=True, capture_output=True)
            try:
                result: AsrResult = self.client.recognize(part)
                cache.write_text(json.dumps({"version": ASR_CONFIG_VERSION, "start_ms": segment.start_ms, "end_ms": segment.end_ms, "request_id": result.request_id, "duration_ms": result.duration_ms, "text": result.text}, ensure_ascii=False), encoding="utf-8")
                return segment.start_ms, segment.end_ms, result.text
            finally:
                part.unlink(missing_ok=True)

        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            futures = {pool.submit(one, segment): segment for segment in segments}
            for future in as_completed(futures):
                if self.cancel_event.is_set():
                    for item in futures:
                        item.cancel()
                    raise AsrPipelineError("任务已取消，已完成缓存会保留。")
                row = future.result()
                with lock:
                    results.append(row)
                    done = len(results)
                if progress:
                    progress({"done": done, "total": len(segments), "uploaded_duration_ms": sum(end - start for start, end, _ in results), "text": row[2]})
        return results, len(results)

    @staticmethod
    def _prepare_source(job: AsrJob) -> tuple[Path, str, str, Path | None]:
        if isinstance(job.source, Path) and job.source.is_file():
            return job.source, job.source.stem, job.source.stem, None
        if not isinstance(job.source, str):
            raise AsrPipelineError("ASR 输入文件不存在。")
        import tempfile
        import yt_dlp
        platform = "bilibili" if "bilibili.com" in job.source.lower() else "youtube"
        cookie = job.bilibili_cookie if platform == "bilibili" else job.youtube_cookie
        temp = Path(tempfile.mkdtemp(prefix="pomelo-asr-source-"))
        options: dict[str, object] = {"quiet": True, "no_warnings": True, "noplaylist": True, "format": "bestaudio/best", "outtmpl": str(temp / "source.%(ext)s"), "noprogress": True}
        if cookie:
            options["cookiefile"] = str(cookie)
        if platform == "bilibili":
            # Bilibili commonly rejects the system proxy with HTTP 567.
            options["proxy"] = job.proxy or ""
        elif job.proxy:
            options["proxy"] = job.proxy
        try:
            with yt_dlp.YoutubeDL(options) as downloader:
                info = downloader.extract_info(job.source, download=True)
            files = [item for item in temp.iterdir() if item.is_file()]
            if not files:
                raise AsrPipelineError("yt-dlp 未获取到音频文件。")
            return files[0], str(info.get("title") or "media"), str(info.get("id") or "unknown"), temp
        except Exception:
            shutil.rmtree(temp, ignore_errors=True)
            raise


def _safe(value: str) -> str:
    import re
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", value).strip(" .")[:150] or "asr"
