import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app_paths


class AppPathTests(unittest.TestCase):
    def test_source_default_is_project_downloads_and_is_created(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(app_paths, "PROJECT_DIR", root), patch.object(app_paths, "is_frozen", return_value=False):
                self.assertEqual(app_paths.media_output_dir(), root / "downloads")
                self.assertEqual(app_paths.ensure_media_output_dir(), root / "downloads")
                self.assertTrue((root / "downloads").is_dir())

    def test_frozen_default_follows_executable_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            executable = root / "POMELO.exe"
            with patch.object(app_paths, "is_frozen", return_value=True), patch.object(app_paths.sys, "executable", str(executable)):
                self.assertEqual(app_paths.media_output_dir(), root / "downloads")

    def test_unwritable_preferred_path_falls_back_without_deleting_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            preferred = root / "not-a-directory"
            preferred.write_text("keep", encoding="utf-8")
            fallback = root / "Downloads" / "POMELO"
            with patch.object(app_paths, "media_fallback_dir", return_value=fallback):
                actual = app_paths.ensure_media_output_dir(preferred)
            self.assertEqual(actual, fallback)
            self.assertEqual(preferred.read_text(encoding="utf-8"), "keep")


if __name__ == "__main__":
    unittest.main()
