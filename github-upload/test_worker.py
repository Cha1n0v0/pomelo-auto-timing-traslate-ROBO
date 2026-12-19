import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import worker


class FakeMediaDownloader:
    request = None

    def __init__(self, progress=None):
        self.progress = progress

    def get_info(self, request):
        self.__class__.request = request
        return SimpleNamespace(
            platform="youtube",
            id="id",
            title="title",
            uploader="author",
            duration=2,
            duration_text="00:00:02",
            thumbnail=None,
            formats=[],
        )

    @staticmethod
    def available_video_heights(_info):
        return [720]

    def download(self, request, _info):
        if self.progress:
            self.progress({"phase": "download", "status": "running", "downloaded_bytes": 2})
        return SimpleNamespace(output_file=request.output_dir / "title.mp4")


class WorkerMediaDispatchTests(unittest.TestCase):
    def test_explicit_media_task_uses_worker_backend_without_api_or_cli(self):
        old_argv = __import__("sys").argv
        with tempfile.TemporaryDirectory() as directory:
            __import__("sys").argv = [
                "worker.py", "--task", "media_download",
                "--url", "https://youtu.be/id",
                "--output-dir", directory,
                "--download-type", "video",
                "--video-quality", "720p",
                "--video-container", "mp4",
                "--audio-format", "original",
            ]
            output = io.StringIO()
            try:
                with patch.object(worker, "MediaDownloader", FakeMediaDownloader), \
                     patch.object(worker, "_load_cli", side_effect=AssertionError("CLI must not load")), \
                     redirect_stdout(output):
                    result = worker.main()
            finally:
                __import__("sys").argv = old_argv
        self.assertEqual(result, 0)
        self.assertEqual(FakeMediaDownloader.request.download_type, "video")
        self.assertEqual(FakeMediaDownloader.request.video_quality, "720p")
        events = [line.removeprefix("PROGRESS_EVENT ") for line in output.getvalue().splitlines() if line.startswith("PROGRESS_EVENT ")]
        self.assertTrue(any(json.loads(line).get("phase") == "media_info" for line in events))
        self.assertTrue(any(json.loads(line).get("phase") == "download" for line in events))


if __name__ == "__main__":
    unittest.main()
