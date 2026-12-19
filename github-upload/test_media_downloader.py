import tempfile
import unittest
from pathlib import Path

from media_downloader import (
    DownloadCancelled,
    DownloadRequest,
    MediaDownloadError,
    MediaDownloader,
    MediaInfo,
)


class FakeYoutubeDL:
    instances = []

    def __init__(self, options):
        self.options = options
        self.__class__.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def extract_info(self, _url, download=False):
        assert download is False
        return {
            "id": "abc123",
            "title": 'A:/测试?视频*',
            "uploader": "作者",
            "duration": 65,
            "webpage_url": "https://www.youtube.com/watch?v=abc123",
            "formats": [
                {"format_id": "18", "height": 360, "vcodec": "avc1"},
                {"format_id": "137", "height": 1080, "vcodec": "avc1"},
                {"format_id": "140", "vcodec": "none", "acodec": "mp4a"},
            ],
        }

    def download(self, _urls):
        output = Path(self.options["outtmpl"].replace("%(ext)s", "mp4"))
        output.write_bytes(b"media")
        item = {
            "status": "downloading",
            "downloaded_bytes": 50,
            "total_bytes": 100,
            "speed": 10,
            "eta": 5,
            "filename": str(output),
            "info_dict": {"vcodec": "avc1"},
        }
        for hook in self.options["progress_hooks"]:
            hook(item)
        item["status"] = "finished"
        item["downloaded_bytes"] = 100
        for hook in self.options["progress_hooks"]:
            hook(item)


class MediaDownloaderTests(unittest.TestCase):
    def setUp(self):
        FakeYoutubeDL.instances.clear()

    def test_platform_detection_and_url_validation(self):
        self.assertEqual(MediaDownloader.detect_platform("https://youtu.be/id"), "youtube")
        self.assertEqual(MediaDownloader.detect_platform("https://www.bilibili.com/video/BV1"), "bilibili")
        with self.assertRaises(MediaDownloadError):
            MediaDownloader.validate_url("https://example.com/video")

    def test_info_and_dynamic_heights(self):
        downloader = MediaDownloader(ydl_factory=FakeYoutubeDL)
        with tempfile.TemporaryDirectory() as directory:
            request = DownloadRequest("https://www.youtube.com/watch?v=abc123", Path(directory))
            info = downloader.get_info(request)
        self.assertEqual(info.duration_text, "00:01:05")
        self.assertEqual(downloader.available_video_heights(info), [1080, 360])

    def test_download_has_safe_name_resume_and_structured_progress(self):
        events = []
        downloader = MediaDownloader(ydl_factory=FakeYoutubeDL, progress=events.append)
        with tempfile.TemporaryDirectory() as directory:
            request = DownloadRequest("https://www.youtube.com/watch?v=abc123", Path(directory))
            result = downloader.download(request)
            self.assertTrue(result.output_file.exists())
            self.assertNotIn(":", result.output_file.name)
            self.assertEqual(result.output_file.read_bytes(), b"media")
        self.assertTrue(any(event.get("percent") == 50.0 for event in events))
        self.assertEqual(events[-1]["status"], "success")
        options = FakeYoutubeDL.instances[-1].options
        self.assertTrue(options["continuedl"])
        self.assertTrue(options["noplaylist"])

    def test_bilibili_defaults_to_direct_connection(self):
        request = DownloadRequest("https://www.bilibili.com/video/BV1", Path("out"))
        self.assertEqual(MediaDownloader._platform_options(request)["proxy"], "")

    def test_three_download_modes_select_only_requested_streams(self):
        root = Path("unused")
        video = DownloadRequest("https://youtu.be/id", root, download_type="video")
        audio = DownloadRequest("https://youtu.be/id", root, download_type="audio", audio_format="m4a")
        video_only = DownloadRequest("https://youtu.be/id", root, download_type="video_only")
        self.assertIn("+bestaudio", MediaDownloader._format_selector(video))
        self.assertEqual(MediaDownloader._format_selector(audio), "bestaudio/best")
        self.assertEqual(MediaDownloader._format_selector(video_only), "bestvideo")

    def test_download_options_do_not_skip_media_and_encode_output_selection(self):
        downloader = MediaDownloader(ydl_factory=FakeYoutubeDL)
        info = MediaInfo("id", "title", "uploader", 1, "youtube", "https://youtu.be/id")
        cases = [
            (DownloadRequest("https://youtu.be/id", Path("out"), "video"), "bestvideo", "mp4"),
            (DownloadRequest("https://youtu.be/id", Path("out"), "audio", audio_format="mp3"), "bestaudio/best", "FFmpegExtractAudio"),
            (DownloadRequest("https://youtu.be/id", Path("out"), "video_only"), "bestvideo", "FFmpegVideoRemuxer"),
        ]
        from unittest.mock import patch
        for request, _selector, expected in cases:
            with self.subTest(mode=request.download_type), patch.object(Path, "mkdir"), patch.object(Path, "exists", return_value=False), patch.object(Path, "glob", return_value=[]):
                with patch.object(FakeYoutubeDL, "download", return_value=None):
                    try:
                        downloader.download(request, info)
                    except MediaDownloadError:
                        # Fake downloader intentionally creates no result file; inspect options.
                        pass
            options = FakeYoutubeDL.instances[-1].options
            self.assertFalse(options["skip_download"])
            self.assertEqual(options["format"], MediaDownloader._format_selector(request))
            if request.download_type == "video":
                self.assertEqual(options["merge_output_format"], "mp4")
            elif request.download_type == "audio":
                self.assertEqual(options["postprocessors"][0]["key"], expected)
            else:
                self.assertEqual(options["postprocessors"][0]["key"], expected)

    def test_cancelled_progress_hook_does_not_complete(self):
        downloader = MediaDownloader()
        downloader.cancel()
        with self.assertRaises(DownloadCancelled):
            downloader._progress_hook({"status": "downloading", "total_bytes": 1, "downloaded_bytes": 0})

    def test_http_error_is_safe_and_localized(self):
        message = MediaDownloader._friendly_error(RuntimeError("HTTP Error 429"))
        self.assertIn("HTTP 429", message)
        self.assertNotIn("Traceback", message)


if __name__ == "__main__":
    unittest.main()
