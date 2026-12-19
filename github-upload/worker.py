"""PyInstaller entry point for the POMELO subtitle CLI worker."""

from __future__ import annotations

import importlib.util
import argparse
import json
import os
import sys
from pathlib import Path

from app_paths import ensure_media_output_dir, resource_dir, runtime_dir
from media_downloader import DownloadRequest, MediaDownloadError, MediaDownloader


def _configure_utf8_stdio() -> None:
    os.environ["PYTHONIOENCODING"] = "utf-8"
    os.environ["PYTHONUTF8"] = "1"
    os.environ["PYTHONUNBUFFERED"] = "1"
    runtime = runtime_dir()
    if runtime.is_dir():
        os.environ["PATH"] = str(runtime) + os.pathsep + os.environ.get("PATH", "")
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace", write_through=True)
    print(
        f"DIAG worker_started runtime={'packaged' if getattr(sys, 'frozen', False) else 'source'} "
        f"executable={sys.executable} cwd={Path.cwd()} "
        f"meipass={getattr(sys, '_MEIPASS', '') or 'none'}"
    )


def _load_cli():
    cli_path = resource_dir() / "youtube-subtitle-tool.py"
    if not cli_path.exists():
        raise FileNotFoundError(f"找不到 Worker 所需的 CLI 文件：{cli_path}")
    spec = importlib.util.spec_from_file_location("pomelo_cli", cli_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"无法加载 CLI 文件：{cli_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main() -> int:
    _configure_utf8_stdio()
    if len(sys.argv) > 1 and sys.argv[1] == "--api-test":
        from openai import OpenAI

        client = OpenAI(
            api_key=os.environ["POMELO_TEST_KEY"],
            base_url=os.environ["POMELO_TEST_BASE_URL"],
            timeout=30,
            max_retries=0,
        )
        client.chat.completions.create(
            model=os.environ["POMELO_TEST_MODEL"],
            messages=[{"role": "user", "content": "Reply with OK"}],
            max_tokens=4,
        )
        print("API_OK")
        return 0
    if len(sys.argv) > 1 and sys.argv[1] == "--task" and len(sys.argv) > 2:
        task_type = sys.argv[2]
        if task_type == "media_download":
            return _run_media_download(sys.argv[3:])
        if task_type not in {"subtitle_download", "translate_only", "asr"}:
            print("未知 Worker 任务类型。")
            return 2
        sys.argv = [sys.argv[0], *sys.argv[3:]]
    cli = _load_cli()
    return int(cli.main())


def _run_media_download(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="pomelo-worker media_download")
    parser.add_argument("--url", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--download-type", choices=["video", "audio", "video_only"], default="video")
    parser.add_argument("--video-quality", default="best")
    parser.add_argument("--video-container", choices=["mp4", "mkv", "webm"], default="mp4")
    parser.add_argument("--audio-format", choices=["original", "mp3", "m4a", "wav", "flac", "opus"], default="original")
    parser.add_argument("--cookie-file")
    parser.add_argument("--proxy")
    parser.add_argument("--info-only", action="store_true")
    args = parser.parse_args(argv)

    def report(event: dict[str, object]) -> None:
        print("PROGRESS_EVENT " + json.dumps(event, ensure_ascii=False), flush=True)

    downloader = MediaDownloader(progress=report)
    request = DownloadRequest(
        url=args.url,
        output_dir=ensure_media_output_dir(Path(args.output_dir)),
        download_type=args.download_type,
        video_quality=args.video_quality,
        video_container=args.video_container,
        audio_format=args.audio_format,
        cookie_file=Path(args.cookie_file) if args.cookie_file else None,
        proxy=args.proxy,
    )
    try:
        report({"phase": "info", "status": "running"})
        info = downloader.get_info(request)
        report({
            "phase": "media_info",
            "status": "success",
            "platform": info.platform,
            "id": info.id,
            "title": info.title,
            "uploader": info.uploader,
            "duration": info.duration,
            "duration_text": info.duration_text,
            "heights": downloader.available_video_heights(info),
            "formats": [
                {
                    "format_id": item.get("format_id"),
                    "ext": item.get("ext"),
                    "height": item.get("height"),
                    "fps": item.get("fps"),
                    "vcodec": item.get("vcodec"),
                    "acodec": item.get("acodec"),
                    "filesize": item.get("filesize") or item.get("filesize_approx"),
                }
                for item in info.formats
            ],
        })
        if args.info_only:
            return 0
        result = downloader.download(request, info)
        print(f"媒体已保存：{result.output_file}")
        return 0
    except MediaDownloadError as error:
        report({"phase": "failed", "status": "failed", "message": str(error)})
        print(f"媒体下载失败：{error}")
        return 1
    except (OSError, ValueError) as error:
        report({"phase": "failed", "status": "failed", "message": "媒体任务执行失败。"})
        print(f"媒体任务执行失败：{type(error).__name__}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
