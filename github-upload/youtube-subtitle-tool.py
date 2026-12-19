"""下载 YouTube 字幕并转换为 SRT 的命令行工具。"""

from __future__ import annotations

import argparse
import html
import importlib.util
import json
import re
import shutil
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from translator import PermanentTranslationError, TranslationError, TranslationStats, translate_srt
from app_paths import default_output_dir, ensure_media_output_dir, is_frozen, media_output_dir, user_data_dir
from asr import AsrError, AsrPermanentError, DeepSeekAsrClient
from asr_pipeline import AsrJob, AsrPipeline, AsrPipelineError
from api_config import diagnostics, load_api_config
from media_downloader import DownloadCancelled, DownloadRequest, MediaDownloadError, MediaDownloader


DEFAULT_LANGUAGES = ["zh-Hans", "zh-CN", "zh"]
OUTPUT_DIRECTORY = default_output_dir()
TRANSLATION_PROJECT_DIR = user_data_dir() if is_frozen() else Path(__file__).resolve().parent


def parse_arguments() -> argparse.Namespace:
    """解析命令行参数。"""
    parser = argparse.ArgumentParser(
        description="仅下载 YouTube 字幕并转换为 SRT 文件。"
    )
    parser.add_argument("url", nargs="?", help="YouTube 视频 URL；使用 --translate-only 时可省略")
    parser.add_argument(
        "--lang",
        default=",".join(DEFAULT_LANGUAGES),
        help="字幕语言代码，多个语言用逗号分隔（默认：zh-Hans,zh-CN,zh）",
    )
    parser.add_argument(
        "--cookies",
        help="Cookie 文件路径（Netscape 格式），用于防止 YouTube 拦截",
    )
    parser.add_argument("--translate", action="store_true", help="下载后翻译字幕")
    parser.add_argument("--target-lang", default="zh-CN", help="目标语言（默认：zh-CN）")
    parser.add_argument("--batch-size", type=int, default=30, help="每批翻译的字幕条数（默认：30）")
    parser.add_argument("--translate-only", metavar="SRT_FILE", help="翻译已有 SRT 文件，不重新下载字幕")
    parser.add_argument("--preview", type=int, metavar="N", help="仅翻译前 N 条字幕")
    parser.add_argument("--output-dir", help="字幕输出目录（默认：项目 subtitles 文件夹）")
    parser.add_argument("--asr", action="store_true", help="使用 DeepSeek 官方 ASR 识别音视频并输出 SRT")
    parser.add_argument("--input-file", help="ASR 本地音频或视频文件；不提供时使用位置参数 URL")
    parser.add_argument("--asr-preview", type=int, choices=[30, 60], help="ASR 预览时长（30 或 60 秒）")
    parser.add_argument("--asr-preview-seconds", type=int, help="ASR 自定义预览时长（秒）")
    parser.add_argument("--asr-concurrency", type=int, default=3, help="ASR 并发请求数（默认：3）")
    parser.add_argument("--keep-asr-temp", action="store_true", help="保留 ASR 临时工作目录")
    parser.add_argument("--bilibili-cookies", help="Bilibili 专用 Netscape Cookie 文件，不会用于 YouTube")
    parser.add_argument("--proxy", help="网络代理，仅用于当前媒体和 ASR 下载流程")
    parser.add_argument("--media-download", action="store_true", help="下载 YouTube 或 Bilibili 音视频")
    parser.add_argument("--download-type", choices=["video", "audio", "video_only"], default="video")
    parser.add_argument("--video-quality", default="best", help="best、2160p、1440p、1080p、720p 等")
    parser.add_argument("--video-container", choices=["mp4", "mkv", "webm"], default="mp4")
    parser.add_argument("--audio-format", choices=["original", "mp3", "m4a", "wav", "flac", "opus"], default="original")
    parser.add_argument("--info-only", action="store_true", help="仅获取媒体信息，不下载")
    return parser.parse_args()


def parse_languages(language_argument: str) -> list[str]:
    """按用户给出的顺序解析语言代码并去重。"""
    languages: list[str] = []
    for language in language_argument.split(","):
        language = language.strip()
        if language and language not in languages:
            languages.append(language)
    return languages


def check_dependencies() -> Any:
    """检查并导入 yt-dlp，同时提示 FFmpeg 状态。"""
    if importlib.util.find_spec("yt_dlp") is None:
        print("错误：未安装 yt-dlp。请运行：python -m pip install -r requirements.txt")
        return None

    import yt_dlp

    if shutil.which("ffmpeg") is None:
        print("提示：当前找不到 FFmpeg。仅下载 json3/VTT 字幕通常不需要 FFmpeg。")
    else:
        print("已检测到 FFmpeg。")
    return yt_dlp


AUTH_ERROR_MARKERS = (
    "sign in to confirm",
    "sign in to verify",
    "confirm you're not a bot",
    "login required",
    "authentication required",
    "需要登录",
    "身份验证",
)


def is_authentication_error(error: BaseException | str) -> bool:
    message = str(error).lower()
    return any(marker.lower() in message for marker in AUTH_ERROR_MARKERS)


def get_video_info(yt_dlp: Any, url: str, cookies: str | None = None) -> dict[str, Any] | None:
    """提取视频和字幕元数据，不下载视频。"""
    options = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "noplaylist": True,
    }
    if cookies:
        options["cookiefile"] = cookies
    try:
        with yt_dlp.YoutubeDL(options) as downloader:
            return downloader.extract_info(url, download=False)
    except Exception as error:
        if is_authentication_error(error):
            print("错误：YouTube 要求身份验证。请在 POMELO 的 Cookie 管理中导入 Netscape 文件；Cookie 失效时请重新导出。")
            return None
        print(f"错误：无法获取视频信息：{error}")
        return None


def choose_subtitle_track(
    info: dict[str, Any], languages: list[str]
) -> tuple[str, dict[str, Any], bool] | None:
    """按语言顺序选择人工字幕或自动字幕，优先 json3。"""
    subtitle_groups = [
        (info.get("subtitles") or {}, False),
        (info.get("automatic_captions") or {}, True),
    ]
    for language in languages:
        for tracks, is_automatic in subtitle_groups:
            available_tracks = tracks.get(language)
            if not available_tracks:
                continue
            json3_tracks = [track for track in available_tracks if track.get("ext") == "json3"]
            selected_track = (json3_tracks or available_tracks)[0]
            return language, selected_track, is_automatic
    return None


def available_languages(info: dict[str, Any]) -> list[str]:
    """返回人工字幕和自动字幕的语言列表。"""
    languages = set((info.get("subtitles") or {}).keys())
    languages.update((info.get("automatic_captions") or {}).keys())
    return sorted(languages)


def clean_text(text: str) -> str:
    """清理字幕中的 HTML 实体和简单标签。"""
    text = html.unescape(text).replace("\r", "")
    text = re.sub(r"<[^>]+>", "", text)
    return re.sub(r"\s+", " ", text).strip()


def format_timestamp(milliseconds: float) -> str:
    """将毫秒转换为 SRT 的时:分:秒,毫秒格式。"""
    total_milliseconds = max(0, round(milliseconds))
    hours, remainder = divmod(total_milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    seconds, milliseconds = divmod(remainder, 1_000)
    return f"{hours:02}:{minutes:02}:{seconds:02},{milliseconds:03}"


def json3_to_srt(payload: dict[str, Any]) -> str:
    """将 YouTube json3 字幕事件转换为 SRT。"""
    entries: list[str] = []
    subtitle_number = 1
    for event in payload.get("events", []):
        start = float(event.get("tStartMs", 0))
        duration = float(event.get("dDurationMs", 0))
        text = clean_text("".join(segment.get("utf8", "") for segment in event.get("segs", [])))
        if not text:
            continue
        end = start + max(duration, 1)
        entries.append(
            f"{subtitle_number}\n{format_timestamp(start)} --> {format_timestamp(end)}\n{text}\n"
        )
        subtitle_number += 1
    return "\n".join(entries)


def vtt_to_srt(content: str) -> str:
    """对 json3 不可用时提供基础 VTT 转换。"""
    entries: list[str] = []
    subtitle_number = 1
    timestamp_pattern = re.compile(
        r"(?P<start>\d{2}:\d{2}:\d{2}\.\d{3})\s+-->\s+(?P<end>\d{2}:\d{2}:\d{2}\.\d{3})"
    )
    lines = content.replace("\r", "").splitlines()
    index = 0
    while index < len(lines):
        match = timestamp_pattern.search(lines[index])
        if not match:
            index += 1
            continue
        text_lines: list[str] = []
        index += 1
        while index < len(lines) and lines[index].strip():
            text_lines.append(lines[index].strip())
            index += 1
        text = clean_text(" ".join(text_lines))
        if text:
            start = match.group("start").replace(".", ",")
            end = match.group("end").replace(".", ",")
            entries.append(f"{subtitle_number}\n{start} --> {end}\n{text}\n")
            subtitle_number += 1
        index += 1
    return "\n".join(entries)


def sanitize_filename(value: str) -> str:
    """移除 Windows 文件名中的非法字符。"""
    sanitized = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", value).strip(" .")
    return sanitized[:150] or "youtube-subtitle"


def download_track(track: dict[str, Any]) -> str | None:
    """下载所选字幕轨道文本。"""
    try:
        request = urllib.request.Request(
            track["url"], headers={"User-Agent": "Mozilla/5.0"}
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.read().decode("utf-8-sig")
    except (KeyError, urllib.error.URLError, TimeoutError, UnicodeError) as error:
        print(f"错误：下载字幕失败：{error}")
        return None


def show_translation_progress(done: int, total: int, batch: int, stats: TranslationStats) -> None:
    percent = done / total * 100 if total else 100
    emit_progress_event(
        "translation",
        status="running",
        done=done,
        total=total,
        percent=percent,
        batch=batch,
        input_tokens=stats.input_tokens,
        output_tokens=stats.output_tokens,
        total_tokens=stats.total_tokens,
    )
    batch_label = str(batch) if batch else "缓存"
    print(
        f"翻译进度：总计 {total} 条 | 批次 {batch_label} | 已完成 {done} 条 | "
        f"{percent:.1f}% | 输入 Token {stats.input_tokens} | "
        f"输出 Token {stats.output_tokens} | 总 Token {stats.total_tokens}"
    )


def emit_progress_event(phase: str, **values: object) -> None:
    print("PROGRESS_EVENT " + json.dumps({"phase": phase, **values}, ensure_ascii=False), flush=True)


def translated_output_path(source_path: Path, source_language: str, target_language: str, preview: int | None) -> Path:
    suffix = f"_{source_language}_{target_language}"
    if preview is not None:
        suffix += f"_preview{preview}"
    return source_path.with_name(source_path.stem + suffix + ".srt")


def infer_source_language(path: Path) -> str:
    match = re.search(r"(?:^|[._])([A-Za-z]{2,3}(?:-[A-Za-z]{2,4})?)$", path.stem)
    return match.group(1) if match else "source"


def translate_file(source_path: Path, target_language: str, batch_size: int, preview: int | None, output_directory: Path | None = None) -> int:
    if not source_path.is_file():
        print(f"错误：找不到 SRT 文件：{source_path}")
        return 1
    try:
        original = source_path.read_text(encoding="utf-8-sig")
        translated, _ = translate_srt(
            original,
            target_language,
            batch_size,
            preview,
            TRANSLATION_PROJECT_DIR,
            progress=show_translation_progress,
        )
        output_path = translated_output_path(source_path, infer_source_language(source_path), target_language, preview)
        if output_directory is not None:
            output_directory.mkdir(parents=True, exist_ok=True)
            output_path = output_directory / output_path.name
        emit_progress_event("output", status="running")
        output_path.write_text(translated, encoding="utf-8")
        emit_progress_event("complete", status="success", percent=100)
        print(f"双语字幕已保存：{output_path}")
        return 0
    except PermanentTranslationError as error:
        print(f"翻译停止：{error}")
        return 1
    except (TranslationError, OSError, UnicodeError) as error:
        print(f"翻译失败：{error}。原始字幕未被删除。")
        return 1


def show_asr_progress(item: dict[str, object]) -> None:
    if item.get("phase") == "translation":
        emit_progress_event("translation", **{key: value for key, value in item.items() if key != "phase"})
        return
    emit_progress_event("asr", status="running", **item)
    print(f"ASR 杩涘害锛氬凡瀹屾垚 {item['done']}/{item['total']} 涓墖娈礬s+| 涓婁紶闊抽 {item['uploaded_duration_ms']} ms")


def show_media_progress(item: dict[str, object]) -> None:
    phase = str(item.get("phase", "download"))
    emit_progress_event(phase, **{key: value for key, value in item.items() if key != "phase"})
    if phase == "download" and "percent" in item:
        print(
            f"媒体下载进度：{float(item['percent']):.1f}% | "
            f"速度 {item.get('speed') or 0} | ETA {item.get('eta') or '-'}"
        )
    elif phase == "merge":
        print("正在使用 FFmpeg 合并或转换媒体……")


def main() -> int:
    arguments = parse_arguments()
    config = load_api_config(TRANSLATION_PROJECT_DIR)
    print(diagnostics(config, network_mode="custom-proxy" if arguments.proxy else "default"))
    if arguments.media_download:
        if not arguments.url:
            print("错误：媒体下载需要提供 YouTube 或 Bilibili URL。")
            return 2
        output_directory = ensure_media_output_dir(Path(arguments.output_dir) if arguments.output_dir else None)
        youtube_cookie = Path(arguments.cookies) if arguments.cookies else None
        bilibili_cookie = Path(arguments.bilibili_cookies) if arguments.bilibili_cookies else None
        platform = MediaDownloader.detect_platform(arguments.url)
        cookie = bilibili_cookie if platform == "bilibili" else youtube_cookie
        if cookie is not None and not cookie.is_file():
            print(f"错误：指定的 Cookie 文件不存在：{cookie}")
            return 1
        request = DownloadRequest(
            url=arguments.url,
            output_dir=output_directory,
            download_type=arguments.download_type,
            video_quality=arguments.video_quality,
            video_container=arguments.video_container,
            audio_format=arguments.audio_format,
            cookie_file=cookie,
            proxy=arguments.proxy,
        )
        downloader = MediaDownloader(progress=show_media_progress)
        try:
            info = downloader.get_info(request)
            print(f"平台：{info.platform} | 标题：{info.title} | 作者：{info.uploader} | 时长：{info.duration_text}")
            heights = downloader.available_video_heights(info)
            print(f"视频清晰度：{', '.join(f'{height}p' for height in heights) or '未知'}")
            if arguments.info_only:
                return 0
            result = downloader.download(request, info)
            print(f"媒体已保存：{result.output_file}")
            return 0
        except DownloadCancelled as error:
            print(f"下载已取消：{error}")
            return 1
        except (MediaDownloadError, OSError, ValueError) as error:
            print(f"媒体下载失败：{error}")
            return 1
    if arguments.asr:
        source: Path | str | None = Path(arguments.input_file) if arguments.input_file else arguments.url
        if source is None:
            print("错误：ASR 请提供 URL，或使用 --input-file 指定本地音频/视频文件。")
            return 2
        if isinstance(source, Path) and not source.is_file():
            print(f"错误：找不到本地媒体文件：{source}")
            return 2
        preview = arguments.asr_preview_seconds if arguments.asr_preview_seconds is not None else arguments.asr_preview
        if preview is not None and preview <= 0:
            print("错误：ASR 预览时长必须大于 0。")
            return 2
        output_directory = Path(arguments.output_dir) if arguments.output_dir else OUTPUT_DIRECTORY
        youtube_cookie = Path(arguments.cookies) if arguments.cookies else None
        bilibili_cookie = Path(arguments.bilibili_cookies) if arguments.bilibili_cookies else None
        for cookie in (youtube_cookie, bilibili_cookie):
            if cookie is not None and not cookie.is_file():
                print(f"错误：指定的 Cookie 文件不存在：{cookie}")
                return 1
        try:
            print("提示：ASR 音频片段将上传至 DeepSeek；ASR 音频时长与文本翻译 Token 分开统计。")
            pipeline = AsrPipeline(DeepSeekAsrClient())
            result = pipeline.run(AsrJob(source=source, output_dir=output_directory, target_language=arguments.target_lang, translate=arguments.translate, preview_seconds=preview, concurrency=arguments.asr_concurrency, keep_temp=arguments.keep_asr_temp, youtube_cookie=youtube_cookie, bilibili_cookie=bilibili_cookie, proxy=arguments.proxy), progress=show_asr_progress)
            emit_progress_event("complete", status="success", percent=100)
            print(f"原文 ASR 字幕已保存：{result.original_srt}")
            if result.translated_srt:
                print(f"双语字幕已保存：{result.translated_srt}")
            print(f"ASR 片段：{result.completed_segments}/{result.total_segments}；翻译 Token：{result.translation_stats.total_tokens}")
            return 0
        except (AsrPermanentError, AsrError, AsrPipelineError, OSError, ValueError) as error:
            print(f"ASR 失败：{error}")
            return 1
    if arguments.translate_only:
        output_directory = Path(arguments.output_dir) if arguments.output_dir else None
        return translate_file(Path(arguments.translate_only), arguments.target_lang, arguments.batch_size, arguments.preview, output_directory)
    if not arguments.url:
        print("错误：请提供 YouTube URL，或使用 --translate-only 指定 SRT 文件。")
        return 2
    languages = parse_languages(arguments.lang)
    if not languages:
        print("错误：--lang 至少需要包含一个语言代码。")
        return 2

    yt_dlp = check_dependencies()
    if yt_dlp is None:
        return 1

    cookie_file = str(Path(arguments.cookies)) if arguments.cookies else None
    if cookie_file and not Path(cookie_file).is_file():
        print("错误：指定的 Cookie 文件不存在，请检查 --cookies 路径。")
        return 1
    emit_progress_event("info", status="running")
    info = get_video_info(yt_dlp, arguments.url, cookie_file)
    if info is None:
        return 1

    selected = choose_subtitle_track(info, languages)
    if selected is None:
        available = ", ".join(available_languages(info)) or "无"
        print(f"没有找到请求的字幕语言：{', '.join(languages)}")
        print(f"该视频可用的字幕语言：{available}")
        return 1

    language, track, is_automatic = selected
    emit_progress_event("download", status="running")
    content = download_track(track)
    if content is None:
        return 1

    subtitle_format = track.get("ext", "").lower()
    try:
        srt_content = json3_to_srt(json.loads(content)) if subtitle_format == "json3" else vtt_to_srt(content)
    except (json.JSONDecodeError, TypeError, ValueError) as error:
        print(f"错误：字幕格式解析失败：{error}")
        return 1
    if not srt_content:
        print("错误：字幕内容为空，无法生成 SRT 文件。")
        return 1

    output_directory = Path(arguments.output_dir) if arguments.output_dir else OUTPUT_DIRECTORY
    output_directory.mkdir(parents=True, exist_ok=True)
    video_id = sanitize_filename(str(info.get("id", "unknown")))
    title = sanitize_filename(str(info.get("title", "youtube-video")))
    output_path = output_directory / f"{title}_{video_id}_{language}.srt"
    output_path.write_text(srt_content + "\n", encoding="utf-8")
    emit_progress_event("download", status="success", percent=100)
    subtitle_type = "自动生成" if is_automatic else "人工"
    print(f"已下载{subtitle_type}字幕（{language}）：{output_path}")
    if arguments.translate:
        try:
            translated, _ = translate_srt(
                srt_content,
                arguments.target_lang,
                arguments.batch_size,
                arguments.preview,
                TRANSLATION_PROJECT_DIR,
                progress=show_translation_progress,
            )
            translated_path = translated_output_path(output_path, language, arguments.target_lang, arguments.preview)
            emit_progress_event("output", status="running")
            translated_path.write_text(translated, encoding="utf-8")
            emit_progress_event("complete", status="success", percent=100)
            print(f"双语字幕已保存：{translated_path}")
        except PermanentTranslationError as error:
            print(f"翻译停止：{error}；原始字幕仍保留：{output_path}")
            return 1
        except (TranslationError, OSError) as error:
            print(f"翻译失败：{error}；原始字幕仍保留：{output_path}")
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
