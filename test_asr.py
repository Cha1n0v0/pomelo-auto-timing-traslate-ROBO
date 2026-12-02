import io
import json
import math
import os
import tempfile
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from contextlib import contextmanager
import shutil
import uuid

from asr import AsrPermanentError, DeepSeekAsrClient
from asr_pipeline import AsrJob, AsrPipeline
from audio_segmenter import SegmentSettings, segment_wav


TEST_TMP_ROOT = Path(__file__).resolve().parent / ".asr-test-tmp"


@contextmanager
def temporary_directory():
    path = TEST_TMP_ROOT / uuid.uuid4().hex
    path.mkdir(parents=True, exist_ok=True)
    try:
        yield str(path)
    finally:
        shutil.rmtree(path, ignore_errors=True)


def make_wav(path: Path, seconds: float = 4.0) -> None:
    rate = 16000
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(rate)
        for index in range(int(rate * seconds)):
            # 1 s speech, 0.6 s silence, 1 s speech, remainder silence.
            t = index / rate
            sample = 0 if 1.0 <= t < 1.6 or t >= 2.6 else int(10000 * math.sin(2 * math.pi * 440 * t))
            audio.writeframesraw(sample.to_bytes(2, "little", signed=True))


class Response:
    status = 200

    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return json.dumps(self.payload).encode()


class AsrTests(unittest.TestCase):
    def test_api_uses_multipart_file_and_validates_response(self):
        captured = {}

        def fake_open(request, timeout):
            captured["request"] = request
            captured["timeout"] = timeout
            return Response({"request_id": "req_1", "text": "你好", "duration_ms": 1200})

        with temporary_directory() as directory:
            path = Path(directory) / "中文 clip.wav"
            make_wav(path, 1)
            with patch("asr.urllib.request.urlopen", fake_open):
                result = DeepSeekAsrClient("key", sleep=lambda _seconds: None).recognize(path)
        self.assertEqual(result.text, "你好")
        self.assertIn("multipart/form-data", captured["request"].headers["Content-type"])
        self.assertIn('name="file"', captured["request"].data.decode("latin1"))
        self.assertEqual(captured["request"].headers["Authorization"], "Bearer key")

    def test_vad_keeps_integer_offsets_and_drops_silence(self):
        with temporary_directory() as directory:
            path = Path(directory) / "voice.wav"
            make_wav(path)
            segments = segment_wav(path, SegmentSettings(padding_ms=0))
        self.assertEqual(len(segments), 2)
        self.assertLessEqual(segments[0].end_ms, segments[1].start_ms)
        self.assertGreaterEqual(segments[1].start_ms, 1600)

    def test_pipeline_cache_and_sorted_srt(self):
        class FakeClient:
            def __init__(self):
                self.calls = []

            def recognize(self, path):
                self.calls.append(path)
                return SimpleNamespace(request_id="x", text="片段" + str(len(self.calls)), duration_ms=100)

        with temporary_directory() as directory, patch.dict(os.environ, {"POMELO_ASR_TEMP_DIR": directory}):
            root = Path(directory)
            source = root / "测试.wav"
            make_wav(source)
            client = FakeClient()
            pipeline = AsrPipeline(client=client, sleep_log=lambda _message: None)
            with patch("asr_pipeline.normalize_audio", side_effect=lambda source_path, _destination: source_path), patch("asr_pipeline.probe_audio", return_value=SimpleNamespace(duration_ms=4000)), patch("subprocess.run", return_value=SimpleNamespace(returncode=0)):
                first = pipeline.run(AsrJob(source=source, output_dir=root / "out"), progress=None)
                second = pipeline.run(AsrJob(source=source, output_dir=root / "out"), progress=None)
            content = first.original_srt.read_text(encoding="utf-8")
        self.assertEqual(first.completed_segments, first.total_segments)
        self.assertEqual(len(client.calls), first.total_segments)
        self.assertEqual(second.completed_segments, first.total_segments)
        self.assertEqual(content.count(" --> "), first.total_segments)
        self.assertLess(content.index("00:00:00"), content.index("00:00:01"))

    def test_invalid_auth_is_permanent(self):
        class Error:
            code = 401

        with temporary_directory() as directory:
            path = Path(directory) / "a.wav"
            make_wav(path, 1)
            with patch("asr.urllib.request.urlopen", side_effect=__import__("urllib").error.HTTPError("x", 401, "x", {}, io.BytesIO())):
                with self.assertRaises(AsrPermanentError):
                    DeepSeekAsrClient("key", sleep=lambda _seconds: None).recognize(path)

    def test_asr_translation_reports_translation_progress(self):
        class FakeClient:
            def recognize(self, _path):
                return SimpleNamespace(request_id="x", text="片段", duration_ms=100)

        events = []

        def fake_translate(content, _target, _batch, _preview, _project, progress=None):
            if progress:
                progress(1, 2, 1, SimpleNamespace(input_tokens=3, output_tokens=4, total_tokens=7))
            return content, SimpleNamespace(input_tokens=3, output_tokens=4, total_tokens=7)

        with temporary_directory() as directory, patch.dict(os.environ, {"POMELO_ASR_TEMP_DIR": directory}):
            root = Path(directory)
            source = root / "translate.wav"
            make_wav(source)
            pipeline = AsrPipeline(client=FakeClient(), sleep_log=lambda _message: None)
            with patch("asr_pipeline.normalize_audio", side_effect=lambda source_path, _destination: source_path), patch("asr_pipeline.probe_audio", return_value=SimpleNamespace(duration_ms=4000)), patch("subprocess.run", return_value=SimpleNamespace(returncode=0)), patch("asr_pipeline.translate_srt", side_effect=fake_translate):
                pipeline.run(AsrJob(source=source, output_dir=root / "out", translate=True), progress=events.append)
        translation_events = [event for event in events if event.get("phase") == "translation"]
        self.assertEqual(translation_events[0]["done"], 1)
        self.assertEqual(translation_events[0]["total_tokens"], 7)

    def test_retryable_429_then_success(self):
        calls = {"count": 0}

        def fake_open(_request, timeout=None):
            calls["count"] += 1
            if calls["count"] == 1:
                import urllib.error
                raise urllib.error.HTTPError("x", 429, "busy", {}, io.BytesIO())
            return Response({"request_id": "req_2", "text": "重试成功", "duration_ms": 900})

        with temporary_directory() as directory:
            path = Path(directory) / "retry.wav"
            make_wav(path, 1)
            with patch("asr.urllib.request.urlopen", fake_open):
                result = DeepSeekAsrClient("key", sleep=lambda _seconds: None).recognize(path)
        self.assertEqual(result.text, "重试成功")
        self.assertEqual(calls["count"], 2)


if __name__ == "__main__":
    unittest.main()
