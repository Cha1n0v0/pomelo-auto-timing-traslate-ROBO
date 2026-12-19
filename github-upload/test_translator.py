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


class AdaptiveCompletions:
    def __init__(self):
        self.calls = []

    def create(self, **kwargs):
        payload = json.loads(kwargs["messages"][1]["content"].split("\n", 1)[1])
        ids = [item["id"] for item in payload["subtitles"]]
        self.calls.append(ids)
        returned = ids if len(ids) <= 5 else ids[: len(ids) // 2]
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps({
                "translations": [{"id": item_id, "translation": f"译文{item_id}"} for item_id in returned]
            }, ensure_ascii=False)))],
            usage=SimpleNamespace(prompt_tokens=1, completion_tokens=1),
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

    def test_partial_batch_is_saved_and_retried_at_smaller_size(self):
        srt = "\n\n".join(
            f"{number}\n00:00:{number:02d},000 --> 00:00:{number:02d},500\n字幕{number}"
            for number in range(1, 31)
        )
        completions = AdaptiveCompletions()
        fake = SimpleNamespace(chat=SimpleNamespace(completions=completions))
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory, patch("translator.time.sleep"):
            translated, stats = translate_srt(srt, "zh-CN", 30, None, Path(directory), client=fake)
            cache_files = list((Path(directory) / "translation_cache").glob("*.json"))
            cached = json.loads(cache_files[0].read_text(encoding="utf-8"))
        self.assertEqual(completions.calls[0], list(range(1, 31)))
        self.assertEqual(completions.calls[1], list(range(16, 31)))
        self.assertEqual(completions.calls[-1], list(range(28, 31)))
        self.assertTrue(all(not set(call) & set(range(1, 16)) for call in completions.calls[1:]))
        self.assertEqual(len(cached["translations"]), 30)
        self.assertEqual(stats.total_tokens, len(completions.calls) * 2)
        self.assertIn("译文30", translated)


if __name__ == "__main__":
    unittest.main()
