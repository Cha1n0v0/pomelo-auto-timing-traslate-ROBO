import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QProcess, QSettings
from PySide6.QtWidgets import QApplication, QLabel, QFrame
from PySide6.QtGui import QColor, QImage

from gui import BackgroundWidget, DEFAULT_APPEARANCE, MainWindow, appearance_settings, load_appearance, parse_progress_event, parse_progress_line, save_appearance


class GuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_progress_parser(self):
        result = parse_progress_line("翻译进度：总计 30 条 | 批次 1 | 已完成 10 条 | 33.3% | 输入 Token 20 | 输出 Token 18 | 总 Token 38")
        self.assertEqual(result["total"], 30)
        self.assertEqual(result["done"], 10)
        self.assertEqual(result["total_tokens"], 38)

    def test_canonical_translation_progress_and_structured_events(self):
        line = "翻译进度：总计 30 条 | 批次 1 | 已完成 10 条 | 33.3% | 输入 Token 20 | 输出 Token 18 | 总计 Token 38"
        result = parse_progress_line(line)
        self.assertEqual(result["done"], 10)
        event = parse_progress_event('PROGRESS_EVENT {"phase":"translation","done":10,"total":30,"percent":33.3,"total_tokens":38}')
        self.assertEqual(event["phase"], "translation")

    def test_translation_events_update_progress_for_all_task_stages(self):
        window = MainWindow()
        window.consume_output('PROGRESS_EVENT {"phase":"download","status":"running"}')
        self.assertEqual(window.progress.minimum(), 0)
        self.assertEqual(window.progress.maximum(), 0)
        window.consume_output('PROGRESS_EVENT {"phase":"translation","done":15,"total":30,"percent":50,"input_tokens":10,"output_tokens":8,"total_tokens":18}')
        self.assertEqual(window.progress.value(), 15)
        self.assertEqual(window.progress.maximum(), 30)
        window.consume_output('PROGRESS_EVENT {"phase":"output","status":"running"}')
        window.consume_output('PROGRESS_EVENT {"phase":"complete","status":"success","percent":100}')
        self.assertEqual(window.progress.value(), 100)
        window.close()

    def test_window_controls_and_argument_generation(self):
        window = MainWindow()
        window.source_edit.setText("https://example.com/video")
        window.source_lang.setCurrentText("ja")
        window.target_lang.setCurrentText("zh-CN")
        window.translate_check.setChecked(True)
        window.preview_check.setChecked(True)
        window.preview_spin.setValue(10)
        arguments = window.build_arguments()
        self.assertIn("--translate", arguments)
        self.assertIn("--preview", arguments)
        window._set_running(True)
        self.assertFalse(window.start_button.isEnabled())
        self.assertTrue(window.cancel_button.isEnabled())
        window._set_running(False)
        self.assertTrue(window.start_button.isEnabled())
        window.close()

    def test_incremental_unicode_stdout_stderr_and_remaining_output(self):
        window = MainWindow()
        window._decode_process_bytes("中文日志\n".encode("utf-8"), "stdout")
        japanese = "日"
        encoded = japanese.encode("utf-8")
        window._decode_process_bytes(encoded[:1], "stdout")
        window._decode_process_bytes(encoded[1:] + "本ログ\n".encode("utf-8"), "stdout")
        window._decode_process_bytes("English 中文\n".encode("utf-8"), "stderr")
        window._decode_process_bytes("退出前的剩余日志".encode("utf-8"), "stderr")
        window._flush_output()
        log = window.log.toPlainText()
        self.assertIn("中文日志", log)
        self.assertIn("日本ログ", log)
        self.assertIn("English 中文", log)
        self.assertIn("退出前的剩余日志", log)
        window.close()

    def test_decoder_reset_between_tasks_and_environment(self):
        window = MainWindow()
        window._decode_process_bytes("第一次任务\n".encode("utf-8"), "stdout")
        window._reset_output_decoders()
        window._decode_process_bytes("第二次任务\n".encode("utf-8"), "stdout")
        self.assertIn("第一次任务", window.log.toPlainText())
        self.assertIn("第二次任务", window.log.toPlainText())
        environment = window._task_environment()
        self.assertEqual(environment.value("PYTHONIOENCODING"), "utf-8")
        self.assertEqual(environment.value("PYTHONUTF8"), "1")
        self.assertEqual(environment.value("PYTHONUNBUFFERED"), "1")
        window.close()

    def test_background_sizes_modes_and_invalid_image_fallback(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
            path = Path(directory) / "wide.png"
            image = QImage(320, 120, QImage.Format.Format_ARGB32)
            image.fill(QColor("#2b8a78"))
            self.assertTrue(image.save(str(path)))
            background = BackgroundWidget()
            background.resize(420, 260)
            for mode in ("cover", "contain", "stretch", "center"):
                settings = DEFAULT_APPEARANCE.copy()
                settings.update({"background_path": str(path), "background_mode": mode, "background_blur": 6})
                background.set_appearance(settings)
                rendered = background.grab()
                self.assertEqual(rendered.size().width(), 420)
                self.assertEqual(rendered.size().height(), 260)
            missing = DEFAULT_APPEARANCE.copy()
            missing["background_path"] = str(Path(directory) / "moved.png")
            background.set_appearance(missing)
            self.assertTrue(background._image.isNull())
            background.set_appearance({**DEFAULT_APPEARANCE, "background_x": 30, "background_y": -20, "background_scale": 150})
            self.assertEqual(background._offset_x, 30)
            self.assertEqual(background._offset_y, -20)
            self.assertEqual(background._scale, 150)
            background.close()

    def test_navigation_readable_languages_output_directory_and_waiting_progress(self):
        window = MainWindow()
        self.assertFalse(window.mode_combo.isVisible())
        self.assertEqual(window.progress.value(), 0)
        window.source_edit.setText("https://example.com/video")
        window.target_lang.setCurrentIndex(1)
        arguments = window.build_arguments()
        self.assertIn("--output-dir", arguments)
        self.assertEqual(arguments[arguments.index("--lang") + 1], "ja")
        self.assertEqual(arguments[arguments.index("--target-lang") + 1], "en")
        window.nav_local.click()
        self.assertEqual(window.mode_combo.currentIndex(), 1)
        self.assertFalse(window.browse_button.isHidden())
        self.assertTrue(window.paste_button.isHidden())
        window.nav_youtube.click()
        self.assertEqual(window.mode_combo.currentIndex(), 0)
        self.assertTrue(window.browse_button.isHidden())
        self.assertFalse(window.paste_button.isHidden())
        window.close()

    def test_media_output_path_controls_are_persistent_and_readable(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
            root = Path(directory) / "中文 路径"
            with patch("gui.load_media_output_directory", return_value=root), patch("gui.save_media_output_directory") as saved:
                window = MainWindow()
                self.assertTrue(window.media_output_label.isReadOnly())
                self.assertEqual(window.media_output_label.toolTip(), str(root))
                self.assertIsNotNone(window.findChild(QLabel, "mediaOutputTitle"))
                selected = root / "日本語 downloads"
                window._set_media_output_directory(selected, custom=True)
                saved.assert_called_with(str(selected), custom=True)
                self.assertEqual(window.media_output_label.text(), str(selected))
                window.reset_media_output_directory()
                saved.assert_called_with(str(Path.cwd() / "downloads"), custom=False)
                self.assertEqual(window.media_output_label.text(), str(Path.cwd() / "downloads"))
                window.close()

    def test_media_page_is_independent_and_has_no_translation_controls(self):
        window = MainWindow()
        window.nav_media.click()
        page = window.page_stack.currentWidget()
        labels = [label.text() for label in page.findChildren(QLabel)]
        self.assertIn("视频链接", labels)
        self.assertNotIn("翻译选项", labels)
        self.assertNotIn("源语言", labels)
        self.assertNotIn("目标语言", labels)
        self.assertNotIn("输入 Token", labels)
        self.assertNotIn("ASR 并发请求", labels)
        self.assertFalse(window.media_start_button.isHidden())
        self.assertEqual(window.media_start_button.text(), "开始下载")
        window.media_type_combo.setCurrentIndex(1)
        self.assertTrue(window.media_quality_combo.isHidden())
        self.assertTrue(window.media_container_combo.isHidden())
        self.assertFalse(window.media_audio_combo.isHidden())
        window.close()

    def test_media_task_routes_to_dedicated_worker_without_translation_flags(self):
        window = MainWindow()
        window.nav_media.click()
        window.media_url_edit.setText("https://youtu.be/abc123")
        window.media_type_combo.setCurrentIndex(0)
        window.media_quality_combo.setCurrentIndex(0)
        args = window.build_arguments()
        self.assertIn("--url", args)
        self.assertIn("--download-type", args)
        self.assertIn("video", args)
        self.assertNotIn("--translate", args)
        self.assertNotIn("--asr", args)
        self.assertNotIn("--lang", args)
        program, process_args = window._process_command()
        self.assertEqual(Path(program).name.lower(), Path(__import__("sys").executable).name.lower())
        self.assertEqual(Path(process_args[0]).name, "worker.py")
        self.assertEqual(process_args[2], "media_download")
        self.assertNotIn("--translate", process_args)
        window.close()

    def test_each_gui_mode_gets_an_explicit_worker_task_type(self):
        window = MainWindow()
        expected = ["subtitle_download", "translate_only", "asr", "media_download"]
        for index, task_type in enumerate(expected):
            window.mode_combo.setCurrentIndex(index)
            _, args = window._process_command()
            self.assertEqual(args[1], "--task")
            self.assertEqual(args[2], task_type)
        window.close()

    def test_media_progress_updates_download_cards_without_subtitle_stats(self):
        window = MainWindow()
        window.nav_media.click()
        window.consume_output(
            'PROGRESS_EVENT {"phase":"download","status":"running","stream":"audio",'
            '"downloaded_bytes":524288,"total_bytes":1048576,"speed":262144,"eta":2,"percent":50}'
        )
        self.assertEqual(window.media_progress.value(), 50)
        self.assertIn("KB/s", window.media_speed_label.text())
        self.assertIn("KB", window.media_downloaded_label.text())
        self.assertEqual(window.media_progress_label.text(), "正在下载音频流")
        window.nav_youtube.click()
        window.nav_media.click()
        self.assertEqual(window.media_downloaded_label.text(), "0 B")
        self.assertEqual(window.media_total_label.text(), "未知")
        window.close()

    def test_media_start_and_cancel_buttons_have_media_task_lifecycle(self):
        class FakeProcess:
            def __init__(self):
                self.terminated = False

            def state(self):
                from PySide6.QtCore import QProcess
                return QProcess.ProcessState.Running

            def terminate(self):
                self.terminated = True

            def waitForFinished(self, _timeout):
                return True

            @staticmethod
            def readAllStandardOutput():
                return b""

            @staticmethod
            def readAllStandardError():
                return b""

        window = MainWindow()
        window.nav_media.click()
        with patch.object(window, "start_task") as start:
            window.media_start_button.click()
            start.assert_called_once()
        fake = FakeProcess()
        window.process = fake
        window._set_running(True)
        window.media_cancel_button.click()
        self.assertTrue(fake.terminated)
        window.process_finished(1, QProcess.ExitStatus.NormalExit)
        self.assertTrue(window.media_start_button.isEnabled())
        self.assertFalse(window.media_cancel_button.isEnabled())
        self.assertNotEqual(window.media_progress.value(), 100)
        window.close()

    def test_pomelo_brand_layout_and_visual_roles(self):
        window = MainWindow()
        brand = window.findChild(QLabel, "sidebarBrand")
        self.assertIsNotNone(brand)
        self.assertEqual(brand.text(), "POMELO")
        self.assertNotIn("\n", brand.text())
        self.assertFalse(hasattr(window, "page_title"))

        section_titles = [label.text() for label in window.findChildren(QLabel, "sectionTitle")]
        self.assertIn("任务来源", section_titles)
        self.assertIn("翻译选项", section_titles)
        self.assertIn("运行日志", section_titles)
        self.assertGreaterEqual(len(window.findChildren(QFrame, "functionCard")), 2)

        stylesheet = window.styleSheet()
        self.assertIn("#33DD99", stylesheet)
        self.assertIn("color: #183C30", stylesheet)
        self.assertIn("#FFFFFF", stylesheet)
        self.assertIn("#DCE8E2", stylesheet)
        self.assertIn("#16855B", stylesheet)
        self.assertNotIn("background: #278777", stylesheet)
        window.close()

    def test_appearance_persistence_and_running_preview(self):
        class FakeSettings:
            def __init__(self):
                self.data = {}

            def value(self, key, default):
                return self.data.get(key, default)

            def setValue(self, key, value):
                self.data[key] = value

            def sync(self):
                pass

        fake = FakeSettings()
        values = DEFAULT_APPEARANCE.copy()
        values.update({"panel_opacity": 64, "background_dim": 50})
        with patch("gui.appearance_settings", return_value=fake):
            save_appearance(values)
            loaded = load_appearance()
        self.assertEqual(loaded["panel_opacity"], 64)
        self.assertEqual(loaded["background_dim"], 50)

        window = MainWindow()
        window._set_running(True)
        preview = DEFAULT_APPEARANCE.copy()
        preview["panel_opacity"] = 70
        window.apply_appearance(preview)
        self.assertFalse(window.start_button.isEnabled())
        self.assertEqual(window.appearance["panel_opacity"], 70)
        window.close()

    def test_legacy_happy_sub_settings_migrate_to_pomelo(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
            root = Path(directory)
            new_dir = root / "POMELO"
            legacy_dir = root / "HAPPY SUB"
            legacy_dir.mkdir(parents=True)
            legacy = QSettings(str(legacy_dir / "appearance.ini"), QSettings.Format.IniFormat)
            legacy.setValue("panel_opacity", 61)
            legacy.setValue("background_path", "")
            legacy.sync()
            with patch("gui.application_data_dir", return_value=new_dir):
                appearance_settings()
                loaded = load_appearance()
            self.assertEqual(loaded["panel_opacity"], 61)
            self.assertTrue((new_dir / "appearance.ini").exists())


if __name__ == "__main__":
    unittest.main()
