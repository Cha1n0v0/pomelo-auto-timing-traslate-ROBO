import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings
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
