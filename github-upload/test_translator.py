import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from translator import TranslationError, parse_translation_json, render_srt, translate_srt


SRT = """1
00:00:01,000 --> 00:00:02,000
今日は来てくれてありがとう。

2
00:00:03,000 --> 00:00:04,000
ゲームを始めよう！
"""


class FakeCompletions:
    def __init__(self):
        self.calls = 0

    def create(self, **kwargs):
        self.calls += 1
        if self.calls == 1:
            content = '{"translations":[{"id":1,"translation":"谢谢你今天来。"}]}'
        else:
            content = json.dumps({"translations": [
                {"id": 1, "translation": "谢谢你今天来。"},
                {"id": 2, "translation": "开始游戏吧！"},
            ]}, ensure_ascii=False)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=content))],
            usage=SimpleNamespace(prompt_tokens=10, completion_tokens=8),
        )


class TranslatorTests(unittest.TestCase):
    def test_json_validation_rejects_missing_and_duplicate_ids(self):
        with self.assertRaises(TranslationError):
            parse_translation_json('{"translations":[{"id":1,"translation":"一"}]}', {1, 2})
        with self.assertRaises(TranslationError):
            parse_translation_json('{"translations":[{"id":1,"translation":"一"},{"id":1,"translation":"二"}]}', {1})

    def test_batch_translation_retry_and_srt_output(self):
        fake = SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions()))
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory, patch("translator.time.sleep"):
            translated, stats = translate_srt(SRT, "zh-CN", 2, None, Path(directory), client=fake)
        self.assertIn("谢谢你今天来。", translated)
        self.assertIn("00:00:03,000 --> 00:00:04,000", translated)
        self.assertEqual(translated.count("\n\n"), 1)
        self.assertEqual(stats.total_tokens, 36)

    def test_preview_renders_only_requested_entries(self):
        fake = SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions()))
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory, patch("translator.time.sleep"):
            translated, _ = translate_srt(SRT, "zh-CN", 30, 1, Path(directory), client=fake)
        self.assertIn("谢谢你今天来。", translated)
        self.assertNotIn("开始游戏吧！", translated)
        self.assertEqual(translated.count("\n\n"), 0)


if __name__ == "__main__":
    unittest.main()
