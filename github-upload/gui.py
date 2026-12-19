"""POMELO：现有 YouTube 字幕 CLI 的 PySide6 图形界面。"""

from __future__ import annotations

import codecs
import json
import os
import re
import shutil
import sys
import uuid
from pathlib import Path

from PySide6.QtCore import QPoint, QProcess, QProcessEnvironment, QSettings, QStandardPaths, QSize, Qt, Signal, QUrl, QTimer
from PySide6.QtGui import QColor, QFont, QIcon, QImage, QImageReader, QLinearGradient, QPainter, QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QColorDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QFrame,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)
from media_downloader import MediaDownloader

from app_paths import (
    bilibili_cookie_path,
    bundle_dir,
    cookie_path,
    default_output_dir,
    ensure_media_output_dir,
    media_output_dir,
    env_path,
    icon_path,
    is_frozen,
    set_windows_app_user_model_id,
    user_data_dir,
    worker_path,
)
from cookie_manager import clear_bilibili_cookie_file, clear_cookie_file, has_bilibili_cookie_file, has_cookie_file, install_bilibili_cookie_file, install_cookie_file
from api_config import load_api_config


PROJECT_DIR = Path(__file__).resolve().parent
CLI_PATH = PROJECT_DIR / "youtube-subtitle-tool.py"
DEFAULT_OUTPUT_DIR = default_output_dir()
APP_ORGANIZATION = "POMELO"
APP_NAME = "POMELO"
DEFAULT_APPEARANCE = {
    "background_path": "",
    "background_mode": "cover",
    "background_dim": 35,
    "background_blur": 0,
    "panel_opacity": 82,
    "accent_color": "#33DD99",
    "background_x": 0,
    "background_y": 0,
    "background_scale": 100,
    "nav_opacity": 92,
    "log_opacity": 88,
}
PROGRESS_PATTERN = re.compile(
    r"总计\s+(?P<total>\d+)\s+条.*?已完成\s+(?P<done>\d+)\s+条.*?"
    r"(?P<percent>[\d.]+)%.*?输入 Token\s+(?P<input>\d+).*?"
    r"输出 Token\s+(?P<output>\d+).*?总 Token\s+(?P<total_tokens>\d+)"
)
ASR_PROGRESS_PATTERN = re.compile(r"ASR 进度：已完成\s+(?P<done>\d+)/(?:\s*)?(?P<total>\d+) 个片段\s+\|\s+上传音频\s+(?P<duration>\d+) ms")


PROGRESS_EVENT_PREFIX = "PROGRESS_EVENT "
CANONICAL_PROGRESS_PATTERN = re.compile(
    r"总计\s+(?P<total>\d+)\s+条.*?已完成\s+(?P<done>\d+)\s+条.*?"
    r"(?P<percent>[\d.]+)%.*?输入 Token\s+(?P<input>\d+).*?"
    r"输出 Token\s+(?P<output>\d+).*?总计 Token\s+(?P<total_tokens>\d+)"
)


def pomelo_icon() -> QIcon:
    return QIcon(str(icon_path("pomelo.ico")))


def set_window_icon(window: QWidget) -> None:
    """Apply the official icon to a top-level window in every environment."""
    icon = pomelo_icon()
    window.setWindowIcon(icon)
    app = QApplication.instance()
    if app is not None and app.windowIcon().isNull():
        app.setWindowIcon(icon)


def parse_progress_line(line: str) -> dict[str, int | float] | None:
    match = CANONICAL_PROGRESS_PATTERN.search(line) or PROGRESS_PATTERN.search(line)
    if not match:
        return None
    values: dict[str, int | float] = {
        "total": int(match.group("total")),
        "done": int(match.group("done")),
        "percent": float(match.group("percent")),
        "input": int(match.group("input")),
        "output": int(match.group("output")),
        "total_tokens": int(match.group("total_tokens")),
    }
    return values


def parse_progress_event(line: str) -> dict[str, object] | None:
    if not line.startswith(PROGRESS_EVENT_PREFIX):
        return None
    try:
        payload = json.loads(line[len(PROGRESS_EVENT_PREFIX):])
    except json.JSONDecodeError:
        return None
    return payload if isinstance(payload, dict) and isinstance(payload.get("phase"), str) else None


def parse_asr_progress_line(line: str) -> dict[str, int] | None:
    match = ASR_PROGRESS_PATTERN.search(line)
    if not match:
        return None
    return {"done": int(match.group("done")), "total": int(match.group("total")), "uploaded_duration_ms": int(match.group("duration"))}


def application_data_dir() -> Path:
    location = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation)
    return Path(location) if location else Path.home() / "AppData" / "Local" / "POMELO"


def legacy_application_data_dir() -> Path:
    """返回旧版 HAPPY SUB 配置目录，用于一次性兼容迁移。"""
    return application_data_dir().parent / "HAPPY SUB"


def appearance_settings() -> QSettings:
    data_dir = application_data_dir()
    data_dir.mkdir(parents=True, exist_ok=True)
    settings = QSettings(str(data_dir / "appearance.ini"), QSettings.Format.IniFormat)
    _migrate_legacy_settings(settings)
    return settings


def _migrate_legacy_settings(settings: QSettings) -> None:
    new_file = Path(settings.fileName())
    legacy_file = legacy_application_data_dir() / "appearance.ini"
    if new_file.exists() or not legacy_file.exists():
        return
    legacy = QSettings(str(legacy_file), QSettings.Format.IniFormat)
    for key in (*DEFAULT_APPEARANCE.keys(), "output_directory"):
        value = legacy.value(key, None)
        if value is not None:
            settings.setValue(key, value)
    old_background = str(legacy.value("background_path", "") or "")
    if old_background and QImageReader(old_background).canRead():
        try:
            settings.setValue("background_path", copy_background_to_app_data(old_background))
        except (OSError, ValueError):
            settings.setValue("background_path", "")
    settings.sync()


def load_appearance() -> dict[str, object]:
    settings = appearance_settings()
    result = DEFAULT_APPEARANCE.copy()
    for key, default in DEFAULT_APPEARANCE.items():
        value = settings.value(key, default)
        if isinstance(default, int):
            try:
                value = int(value)
            except (TypeError, ValueError):
                value = default
        result[key] = value
    path = str(result["background_path"] or "")
    if path and not QImageReader(path).canRead():
        result["background_path"] = ""
    result["background_dim"] = max(0, min(90, int(result["background_dim"])))
    result["background_blur"] = max(0, min(30, int(result["background_blur"])))
    result["panel_opacity"] = max(20, min(100, int(result["panel_opacity"])))
    result["background_x"] = max(-100, min(100, int(result["background_x"])))
    result["background_y"] = max(-100, min(100, int(result["background_y"])))
    result["background_scale"] = max(100, min(200, int(result["background_scale"])))
    result["nav_opacity"] = max(20, min(100, int(result["nav_opacity"])))
    result["log_opacity"] = max(20, min(100, int(result["log_opacity"])))
    if not QColor(str(result["accent_color"])).isValid():
        result["accent_color"] = DEFAULT_APPEARANCE["accent_color"]
    if result["background_mode"] not in {"cover", "contain", "stretch", "center"}:
        result["background_mode"] = "cover"
    return result


def save_appearance(values: dict[str, object]) -> None:
    settings = appearance_settings()
    for key in DEFAULT_APPEARANCE:
        settings.setValue(key, values.get(key, DEFAULT_APPEARANCE[key]))
    settings.sync()


def load_output_directory() -> str:
    settings = appearance_settings()
    value = str(settings.value("output_directory", str(DEFAULT_OUTPUT_DIR)) or DEFAULT_OUTPUT_DIR)
    return value


def save_output_directory(path: str) -> None:
    settings = appearance_settings()
    settings.setValue("output_directory", path)
    settings.sync()


def load_media_output_directory() -> Path:
    settings = appearance_settings()
    raw = str(settings.value("media_output_directory", "") or "").strip()
    custom_value = settings.value("media_output_directory_custom", False)
    custom = custom_value is True or str(custom_value).strip().lower() in {"1", "true", "yes"}
    legacy_default = user_data_dir() / "downloads"
    if raw and Path(raw) == legacy_default and not custom:
        # This was the old automatic frozen-build default, not a user choice.
        raw = ""
        settings.remove("media_output_directory")
        settings.sync()
    preferred = Path(raw) if raw else None
    return ensure_media_output_dir(preferred)


def save_media_output_directory(path: str, *, custom: bool) -> None:
    settings = appearance_settings()
    if custom:
        settings.setValue("media_output_directory", path)
    else:
        # Keep automatic defaults relocatable when the EXE/project moves.
        settings.remove("media_output_directory")
    settings.setValue("media_output_directory_custom", custom)
    settings.sync()


def media_output_directory_is_custom() -> bool:
    value = appearance_settings().value("media_output_directory_custom", False)
    return value is True or str(value).strip().lower() in {"1", "true", "yes"}


def copy_background_to_app_data(source: str) -> str:
    image_path = Path(source)
    reader = QImageReader(str(image_path))
    if not reader.canRead():
        raise ValueError("无法读取图片，文件可能损坏或格式不受支持。")
    image = reader.read()
    if image.isNull():
        raise ValueError("无法读取图片，文件可能损坏。")
    target_dir = application_data_dir() / "backgrounds"
    target_dir.mkdir(parents=True, exist_ok=True)
    suffix = image_path.suffix.lower() if image_path.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"} else ".png"
    target = target_dir / f"background_{uuid.uuid4().hex}{suffix}"
    if suffix == image_path.suffix.lower():
        shutil.copy2(image_path, target)
    elif not image.save(str(target)):
        raise ValueError("无法保存背景图片副本。")
    return str(target)


class BackgroundWidget(QWidget):
    """在主窗口级别绘制并缓存背景，不让子控件覆盖背景。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._path = ""
        self._mode = "cover"
        self._dim = 35
        self._blur = 0
        self._offset_x = 0
        self._offset_y = 0
        self._scale = 100
        self._image = QImage()
        self._rendered = QImage()
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)

    def set_appearance(self, values: dict[str, object]) -> None:
        path = str(values.get("background_path", "") or "")
        self._path = path if path and QImageReader(path).canRead() else ""
        self._mode = str(values.get("background_mode", "cover"))
        self._dim = max(0, min(90, int(values.get("background_dim", 35))))
        self._blur = max(0, min(30, int(values.get("background_blur", 0))))
        self._offset_x = max(-100, min(100, int(values.get("background_x", 0))))
        self._offset_y = max(-100, min(100, int(values.get("background_y", 0))))
        self._scale = max(100, min(200, int(values.get("background_scale", 100))))
        self._image = QImage(self._path) if self._path else QImage()
        self._rendered = QImage()
        self.update()

    def resizeEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        self._rendered = QImage()
        super().resizeEvent(event)

    def _render_background(self) -> QImage:
        size = self.size()
        canvas = QImage(size, QImage.Format.Format_ARGB32_Premultiplied)
        painter = QPainter(canvas)
        if self._image.isNull():
            gradient = QLinearGradient(0, 0, size.width(), size.height())
            gradient.setColorAt(0, QColor("#111827"))
            gradient.setColorAt(1, QColor("#0b1020"))
            painter.fillRect(canvas.rect(), gradient)
        else:
            source = self._image
            scale = self._scale / 100
            scaled_size = QSize(max(1, int(size.width() * scale)), max(1, int(size.height() * scale)))
            if self._mode == "stretch":
                target = canvas.rect().adjusted(
                    int(-size.width() * (scale - 1) / 2),
                    int(-size.height() * (scale - 1) / 2),
                    int(size.width() * (scale - 1) / 2),
                    int(size.height() * (scale - 1) / 2),
                )
            elif self._mode == "contain":
                scaled = source.scaled(scaled_size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
                target = scaled.rect()
                target.moveCenter(canvas.rect().center() + QPoint(self._offset_x, self._offset_y))
            elif self._mode == "center":
                target = source.scaled(scaled_size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation).rect()
                target.moveCenter(canvas.rect().center() + QPoint(self._offset_x, self._offset_y))
            else:
                scaled = source.scaled(scaled_size, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
                target = scaled.rect()
                target.moveCenter(canvas.rect().center() + QPoint(self._offset_x, self._offset_y))
            if self._mode == "stretch":
                target.moveCenter(canvas.rect().center() + QPoint(self._offset_x, self._offset_y))
            if self._blur:
                # Multiple low-opacity offset draws provide a cached, lightweight blur
                # without applying an effect to the whole window.
                radius = max(1, min(8, self._blur // 4 + 1))
                painter.setOpacity(1 / (radius * 2 + 1))
                for offset in range(-radius, radius + 1):
                    painter.drawImage(target.translated(offset, 0), source)
                    painter.drawImage(target.translated(0, offset), source)
                painter.setOpacity(1.0)
            else:
                painter.drawImage(target, source)
        if self._dim:
            painter.fillRect(canvas.rect(), QColor(0, 0, 0, int(255 * self._dim / 100)))
        painter.end()
        return canvas

    def paintEvent(self, event) -> None:  # type: ignore[no-untyped-def]
        if self._rendered.isNull() or self._rendered.size() != self.size():
            self._rendered = self._render_background()
        painter = QPainter(self)
        painter.drawImage(0, 0, self._rendered)
        painter.end()


def load_env_values() -> dict[str, str]:
    config = load_api_config()
    return {"DEEPSEEK_API_KEY": config.api_key, "DEEPSEEK_BASE_URL": config.base_url, "DEEPSEEK_MODEL": config.model}


def save_env_values(values: dict[str, str]) -> None:
    config_path = env_path()
    config_path.parent.mkdir(parents=True, exist_ok=True)
    existing = config_path.read_text(encoding="utf-8-sig").splitlines() if config_path.exists() else []
    updated: list[str] = []
    seen: set[str] = set()
    for line in existing:
        stripped = line.strip()
        key = stripped.split("=", 1)[0].strip() if "=" in stripped and not stripped.startswith("#") else ""
        if key in values:
            updated.append(f"{key}={values[key]}")
            seen.add(key)
        else:
            updated.append(line)
    for key, value in values.items():
        if key not in seen:
            updated.append(f"{key}={value}")
    config_path.write_text("\n".join(updated).rstrip() + "\n", encoding="utf-8")


class CookieDialog(QDialog):
    """Import, replace, or clear local Netscape cookies without displaying them."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        set_window_icon(self)
        self.setWindowTitle("POMELO · Cookie 管理")
        if parent is not None:
            self.setStyleSheet(parent.styleSheet())
        self.setMinimumWidth(560)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("平台 Cookie 分开保存，不会跨平台发送；仅用于用户授权访问的内容。"))
        self.platform_combo = QComboBox()
        self.platform_combo.addItems(["YouTube", "Bilibili"])
        self.platform_combo.currentIndexChanged.connect(lambda _index: self.refresh())
        layout.addWidget(self.platform_combo)
        self.status_label = QLabel()
        layout.addWidget(self.status_label)
        buttons = QHBoxLayout()
        import_button = QPushButton("导入 / 替换 Cookie")
        clear_button = QPushButton("清除 Cookie")
        close_button = QPushButton("关闭")
        import_button.clicked.connect(self.import_cookie)
        clear_button.clicked.connect(self.clear_cookie)
        close_button.clicked.connect(self.accept)
        buttons.addWidget(import_button)
        buttons.addWidget(clear_button)
        buttons.addStretch()
        buttons.addWidget(close_button)
        layout.addLayout(buttons)
        tutorial = QLabel('<a href="https://github.com/yt-dlp/yt-dlp/wiki/FAQ#how-do-i-pass-cookies-to-yt-dlp">官方教程：如何导出并使用 Cookie</a>')
        tutorial.setOpenExternalLinks(True)
        layout.addWidget(tutorial)
        self.refresh()

    def refresh(self) -> None:
        present = has_cookie_file() if self.platform_combo.currentIndex() == 0 else has_bilibili_cookie_file()
        self.status_label.setText("状态：已导入" if present else "状态：未导入")

    def import_cookie(self) -> None:
        source, _ = QFileDialog.getOpenFileName(self, "选择 Netscape Cookie 文件", str(Path.home()), "Cookie 文件 (*.txt);;所有文件 (*.*)")
        if not source:
            return
        try:
            installer = install_cookie_file if self.platform_combo.currentIndex() == 0 else install_bilibili_cookie_file
            installer(Path(source))
            self.refresh()
        except (OSError, ValueError) as error:
            QMessageBox.critical(self, "Cookie 导入失败", str(error))

    def clear_cookie(self) -> None:
        try:
            clearer = clear_cookie_file if self.platform_combo.currentIndex() == 0 else clear_bilibili_cookie_file
            clearer()
            self.refresh()
        except OSError as error:
            QMessageBox.critical(self, "Cookie 清除失败", str(error))


class SettingsDialog(QDialog):
    """DeepSeek 配置窗口；API Key 使用密码控件且不会写入日志。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        set_window_icon(self)
        self.setWindowTitle("POMELO · API 设置")
        if parent is not None:
            self.setStyleSheet(parent.styleSheet())
        self.setMinimumWidth(520)
        values = load_env_values()

        self.key_edit = QLineEdit(values["DEEPSEEK_API_KEY"])
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.base_edit = QLineEdit(values["DEEPSEEK_BASE_URL"])
        self.model_edit = QLineEdit(values["DEEPSEEK_MODEL"])
        form = QFormLayout()
        form.addRow("DeepSeek API Key", self.key_edit)
        form.addRow("API Base URL", self.base_edit)
        form.addRow("模型名称", self.model_edit)

        self.status_label = QLabel("")
        self.cookie_label = QLabel(self._cookie_status())
        self.cookie_import_button = QPushButton("导入 / 替换 Cookie")
        self.cookie_clear_button = QPushButton("清除 Cookie")
        self.cookie_import_button.clicked.connect(self.import_cookie)
        self.cookie_clear_button.clicked.connect(self.clear_cookie)
        self.test_button = QPushButton("测试 API 连接")
        self.save_button = QPushButton("保存配置")
        close_button = QPushButton("关闭")
        self.test_button.clicked.connect(self.test_connection)
        self.save_button.clicked.connect(self.save)
        close_button.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.addWidget(self.test_button)
        buttons.addStretch()
        buttons.addWidget(self.save_button)
        buttons.addWidget(close_button)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        cookie_row = QHBoxLayout()
        cookie_row.addWidget(QLabel("YouTube Cookie"))
        cookie_row.addWidget(self.cookie_label, 1)
        cookie_row.addWidget(self.cookie_import_button)
        cookie_row.addWidget(self.cookie_clear_button)
        layout.addLayout(cookie_row)
        layout.addWidget(self.status_label)
        layout.addLayout(buttons)
        self.test_process: QProcess | None = None
        self._test_stdout_decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self._test_stderr_decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")

    def values(self) -> dict[str, str]:
        return {
            "DEEPSEEK_API_KEY": self.key_edit.text().strip(),
            "DEEPSEEK_BASE_URL": self.base_edit.text().strip(),
            "DEEPSEEK_MODEL": self.model_edit.text().strip(),
        }

    def _cookie_status(self) -> str:
        return "已导入" if cookie_path().is_file() else "未导入"

    def import_cookie(self) -> None:
        source, _ = QFileDialog.getOpenFileName(self, "选择 YouTube Cookie 文件", str(PROJECT_DIR), "Cookie 文件 (*.txt);;所有文件 (*.*)")
        if not source:
            return
        try:
            install_cookie_file(Path(source))
            self.cookie_label.setText(self._cookie_status())
        except OSError as error:
            QMessageBox.critical(self, "Cookie 导入失败", str(error))

    def clear_cookie(self) -> None:
        try:
            clear_cookie_file()
            self.cookie_label.setText(self._cookie_status())
        except OSError as error:
            QMessageBox.critical(self, "Cookie 清除失败", str(error))

    def save(self) -> None:
        values = self.values()
        if not all(values.values()):
            QMessageBox.warning(self, "配置不完整", "请填写 API Key、Base URL 和模型名称。")
            return
        try:
            save_env_values(values)
        except OSError as error:
            QMessageBox.critical(self, "保存失败", str(error))
            return
        self.status_label.setText("配置已保存。")

    def test_connection(self) -> None:
        values = self.values()
        if not all(values.values()):
            self.status_label.setText("请先填写完整 API 配置。")
            return
        if self.test_process and self.test_process.state() != QProcess.ProcessState.NotRunning:
            return
        self.test_process = QProcess(self)
        self._test_stdout_decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self._test_stderr_decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        environment = QProcessEnvironment.systemEnvironment()
        environment.insert("POMELO_TEST_KEY", values["DEEPSEEK_API_KEY"])
        environment.insert("POMELO_TEST_BASE_URL", values["DEEPSEEK_BASE_URL"])
        environment.insert("POMELO_TEST_MODEL", values["DEEPSEEK_MODEL"])
        self.test_process.setProcessEnvironment(environment)
        code = (
            "import os; from openai import OpenAI; "
            "c=OpenAI(api_key=os.environ['POMELO_TEST_KEY'], "
            "base_url=os.environ['POMELO_TEST_BASE_URL'], timeout=30, max_retries=0); "
            "r=c.chat.completions.create(model=os.environ['POMELO_TEST_MODEL'], "
            "messages=[{'role':'user','content':'Reply with OK'}], max_tokens=4); print('API_OK')"
        )
        self.test_button.setEnabled(False)
        self.status_label.setText("正在测试 API 连接……")
        self.test_process.finished.connect(self._test_finished)
        if is_frozen():
            self.test_process.start(str(worker_path()), ["--api-test"])
        else:
            self.test_process.start(sys.executable, ["-c", code])

    def _test_finished(self, exit_code: int, _exit_status: QProcess.ExitStatus) -> None:
        assert self.test_process is not None
        output = self._test_stdout_decoder.decode(bytes(self.test_process.readAllStandardOutput()), final=True)
        error = self._test_stderr_decoder.decode(bytes(self.test_process.readAllStandardError()), final=True)
        self.test_button.setEnabled(True)
        if exit_code == 0 and "API_OK" in output:
            self.status_label.setText("API 连接成功。")
        else:
            self.status_label.setText("API 连接失败，请检查配置或网络。")
            if error:
                self.status_label.setToolTip(error[-500:])


class PersonalizationDialog(QDialog):
    """外观设置窗口，修改控件时立即向主窗口发送预览。"""

    preview_requested = Signal(dict)

    def __init__(self, main_window: "MainWindow") -> None:
        super().__init__(main_window)
        set_window_icon(self)
        self.main_window = main_window
        self.setWindowTitle("POMELO · 个性化设置")
        self.setStyleSheet(main_window.styleSheet())
        self.setMinimumWidth(560)
        self.values = main_window.appearance.copy()

        self.background_label = QLabel(self._background_text())
        choose = QPushButton("导入背景图片")
        clear = QPushButton("清除背景图片")
        default_background = QPushButton("恢复默认背景")
        choose.clicked.connect(self.choose_background)
        clear.clicked.connect(lambda: self._set_value("background_path", ""))
        default_background.clicked.connect(self.restore_defaults)
        background_buttons = QHBoxLayout()
        background_buttons.addWidget(choose)
        background_buttons.addWidget(clear)
        background_buttons.addWidget(default_background)

        self.mode_combo = QComboBox()
        self.mode_combo.addItem("等比例填充（允许裁剪）", "cover")
        self.mode_combo.addItem("等比例适应（完整显示）", "contain")
        self.mode_combo.addItem("拉伸填充", "stretch")
        self.mode_combo.addItem("居中显示", "center")
        self.mode_combo.setCurrentIndex(max(0, self.mode_combo.findData(self.values["background_mode"])))
        self.mode_combo.currentIndexChanged.connect(lambda: self._set_value("background_mode", self.mode_combo.currentData()))

        self.dim_slider, dim_value = self._make_slider(0, 90, int(self.values["background_dim"]))
        self.blur_slider, blur_value = self._make_slider(0, 30, int(self.values["background_blur"]))
        self.x_slider, x_value = self._make_slider(-100, 100, int(self.values["background_x"]))
        self.y_slider, y_value = self._make_slider(-100, 100, int(self.values["background_y"]))
        self.scale_slider, scale_value = self._make_slider(100, 200, int(self.values["background_scale"]))
        self.opacity_slider, opacity_value = self._make_slider(20, 100, int(self.values["panel_opacity"]))
        self.nav_opacity_slider, nav_value = self._make_slider(20, 100, int(self.values["nav_opacity"]))
        self.log_opacity_slider, log_value = self._make_slider(20, 100, int(self.values["log_opacity"]))
        self.dim_slider.valueChanged.connect(lambda value: self._set_value("background_dim", value))
        self.blur_slider.valueChanged.connect(lambda value: self._set_value("background_blur", value))
        self.x_slider.valueChanged.connect(lambda value: self._set_value("background_x", value))
        self.y_slider.valueChanged.connect(lambda value: self._set_value("background_y", value))
        self.scale_slider.valueChanged.connect(lambda value: self._set_value("background_scale", value))
        self.opacity_slider.valueChanged.connect(lambda value: self._set_value("panel_opacity", value))
        self.nav_opacity_slider.valueChanged.connect(lambda value: self._set_value("nav_opacity", value))
        self.log_opacity_slider.valueChanged.connect(lambda value: self._set_value("log_opacity", value))

        self.pure_background_check = QCheckBox("纯背景预览（暂时隐藏功能面板）")
        self.pure_background_check.toggled.connect(lambda checked: self._set_value("background_only", checked))

        self.accent_edit = QLineEdit(str(self.values["accent_color"]))
        self.accent_button = QPushButton("选择颜色")
        self.accent_button.clicked.connect(self.choose_accent)
        accent_row = QHBoxLayout()
        accent_row.addWidget(self.accent_edit)
        accent_row.addWidget(self.accent_button)
        self.accent_edit.editingFinished.connect(lambda: self._set_value("accent_color", self.accent_edit.text().strip()))

        form = QFormLayout()
        form.addRow("当前背景", self.background_label)
        form.addRow("背景显示方式", self.mode_combo)
        form.addRow("背景暗化", self._with_value(self.dim_slider, dim_value, "%"))
        form.addRow("背景模糊", self._with_value(self.blur_slider, blur_value, " px"))
        form.addRow("水平偏移", self._with_value(self.x_slider, x_value, " px"))
        form.addRow("垂直偏移", self._with_value(self.y_slider, y_value, " px"))
        form.addRow("背景缩放", self._with_value(self.scale_slider, scale_value, "%"))
        form.addRow("功能面板不透明度", self._with_value(self.opacity_slider, opacity_value, "%"))
        form.addRow("导航栏不透明度", self._with_value(self.nav_opacity_slider, nav_value, "%"))
        form.addRow("日志窗口不透明度", self._with_value(self.log_opacity_slider, log_value, "%"))
        form.addRow("主题强调色", accent_row)
        form.addRow(self.pure_background_check)

        self.save_button = QPushButton("保存配置")
        reset = QPushButton("恢复默认设置")
        close = QPushButton("关闭")
        self.save_button.clicked.connect(self.save)
        reset.clicked.connect(self.restore_defaults)
        close.clicked.connect(self.close)
        buttons = QHBoxLayout()
        buttons.addWidget(self.save_button)
        buttons.addWidget(reset)
        buttons.addStretch()
        buttons.addWidget(close)

        layout = QVBoxLayout(self)
        layout.addLayout(background_buttons)
        layout.addLayout(form)
        layout.addLayout(buttons)

    @staticmethod
    def _make_slider(minimum: int, maximum: int, value: int) -> tuple[QSlider, QLabel]:
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(minimum, maximum)
        slider.setValue(value)
        label = QLabel(str(value))
        slider.valueChanged.connect(lambda number: label.setText(str(number)))
        return slider, label

    @staticmethod
    def _with_value(widget: QWidget, label: QLabel, suffix: str) -> QWidget:
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(widget)
        layout.addWidget(label)
        layout.addWidget(QLabel(suffix))
        return row

    def _background_text(self) -> str:
        path = str(self.values.get("background_path", "") or "")
        return Path(path).name if path else "未设置（使用默认背景）"

    def _set_value(self, key: str, value: object) -> None:
        if key == "accent_color" and not QColor(str(value)).isValid():
            return
        self.values[key] = value
        if key == "background_path":
            self.background_label.setText(self._background_text())
        self.preview_requested.emit(self.values.copy())

    def choose_background(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "导入背景图片", str(PROJECT_DIR), "图片 (*.jpg *.jpeg *.png *.webp)")
        if not path:
            return
        try:
            stored_path = copy_background_to_app_data(path)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "背景图片不可用", str(error))
            return
        self._set_value("background_path", stored_path)

    def choose_accent(self) -> None:
        color = QColorDialog.getColor(QColor(str(self.values["accent_color"])), self, "选择主题强调色")
        if color.isValid():
            self.accent_edit.setText(color.name())
            self._set_value("accent_color", color.name())

    def restore_defaults(self) -> None:
        self.values = DEFAULT_APPEARANCE.copy()
        self.mode_combo.setCurrentIndex(0)
        self.dim_slider.setValue(35)
        self.blur_slider.setValue(0)
        self.x_slider.setValue(0)
        self.y_slider.setValue(0)
        self.scale_slider.setValue(100)
        self.opacity_slider.setValue(82)
        self.nav_opacity_slider.setValue(92)
        self.log_opacity_slider.setValue(88)
        self.accent_edit.setText(str(self.values["accent_color"]))
        self.pure_background_check.setChecked(False)
        self.background_label.setText(self._background_text())
        self.preview_requested.emit(self.values.copy())

    def save(self) -> None:
        save_appearance(self.values)
        self.main_window.appearance = self.values.copy()
        self.main_window.apply_appearance(self.values)
        self.accept()


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        set_window_icon(self)
        app = QApplication.instance()
        if app is not None:
            app.setOrganizationName(APP_ORGANIZATION)
            app.setApplicationName(APP_NAME)
        self.setWindowTitle("POMELO")
        self.resize(1000, 760)
        self.process: QProcess | None = None
        self._media_info_only = False
        self._media_info: dict[str, object] | None = None
        self._use_cookie_for_current_task = False
        self._auth_retry_attempted = False
        self._reset_output_decoders()
        self.appearance = load_appearance()
        self.personalization_dialog: PersonalizationDialog | None = None
        self._build_ui()
        self.apply_appearance(self.appearance)

    def _build_ui(self) -> None:
        self.background = BackgroundWidget()
        self.setCentralWidget(self.background)
        outer = QHBoxLayout(self.background)
        outer.setContentsMargins(18, 18, 18, 18)
        outer.setSpacing(16)
        self._build_sidebar(outer)
        content = QWidget()
        content.setObjectName("contentRoot")
        self.content_root = content
        outer.addWidget(content, 1)
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(6, 4, 6, 4)
        self.page_stack = QStackedWidget()
        content_layout.addWidget(self.page_stack)
        self.legacy_page = QWidget()
        self.page_stack.addWidget(self.legacy_page)
        root = QVBoxLayout(self.legacy_page)
        root.setContentsMargins(0, 0, 0, 0)
        source_section = QWidget()
        source_section_layout = QVBoxLayout(source_section)
        source_section_layout.setContentsMargins(0, 0, 0, 0)
        source_section_layout.setSpacing(10)
        source_title = QLabel("任务来源")
        source_title.setObjectName("sectionTitle")
        source_section_layout.addWidget(source_title)
        source_group = QFrame()
        source_group.setObjectName("functionCard")
        source_layout = QVBoxLayout(source_group)
        source_layout.setContentsMargins(16, 16, 16, 16)
        source_layout.setSpacing(10)
        self.mode_combo = QComboBox()
        self.mode_combo.addItems(["YouTube 下载", "本地 SRT 翻译", "语音识别（ASR）", "音视频下载"])
        self.mode_combo.currentIndexChanged.connect(self._update_mode)
        self.asr_source_type = QComboBox()
        self.asr_source_type.addItems(["YouTube 视频", "Bilibili 视频", "本地音频 / 视频"])
        self.asr_source_type.setVisible(False)
        self.asr_source_type.currentIndexChanged.connect(self._update_asr_source)
        source_layout.addWidget(self.asr_source_type)

        url_row = QHBoxLayout()
        url_row.addWidget(QLabel("URL / SRT"))
        self.source_edit = QLineEdit()
        self.source_edit.setPlaceholderText("输入 YouTube URL，或切换到本地 SRT 模式")
        self.browse_button = QPushButton("选择文件")
        self.browse_button.clicked.connect(self.choose_srt)
        self.browse_button.setVisible(False)
        self.paste_button = QPushButton("粘贴")
        self.paste_button.clicked.connect(self.paste_source)
        url_row.addWidget(self.source_edit, 1)
        url_row.addWidget(self.paste_button)
        url_row.addWidget(self.browse_button)
        source_layout.addLayout(url_row)
        self.asr_preview_combo = QComboBox()
        self.asr_preview_combo.addItem("完整识别", 0)
        self.asr_preview_combo.addItem("预览 30 秒", 30)
        self.asr_preview_combo.addItem("预览 60 秒", 60)
        self.asr_preview_combo.addItem("自定义预览（使用 CLI）", -1)
        self.asr_preview_combo.setVisible(False)
        source_layout.addWidget(self.asr_preview_combo)
        source_section_layout.addWidget(source_group)
        root.addWidget(source_section)

        options_section = QWidget()
        options_section_layout = QVBoxLayout(options_section)
        options_section_layout.setContentsMargins(0, 0, 0, 0)
        options_section_layout.setSpacing(10)
        options_title = QLabel("翻译选项")
        options_title.setObjectName("sectionTitle")
        options_section_layout.addWidget(options_title)
        options_group = QFrame()
        options_group.setObjectName("functionCard")
        options_layout = QFormLayout(options_group)
        options_layout.setContentsMargins(16, 16, 16, 16)
        options_layout.setVerticalSpacing(10)
        language_row = QHBoxLayout()
        self.source_lang = QComboBox()
        self.source_lang.setEditable(True)
        for label, code in [("日语（ja）", "ja"), ("英语（en）", "en"), ("简体中文（zh-CN）", "zh-CN"), ("简体中文（zh-Hans）", "zh-Hans"), ("韩语（ko）", "ko")]:
            self.source_lang.addItem(label, code)
        self.target_lang = QComboBox()
        self.target_lang.setEditable(True)
        for label, code in [("简体中文（zh-CN）", "zh-CN"), ("英语（en）", "en"), ("日语（ja）", "ja"), ("韩语（ko）", "ko")]:
            self.target_lang.addItem(label, code)
        language_row.addWidget(QLabel("源语言"))
        language_row.addWidget(self.source_lang)
        language_row.addWidget(QLabel("目标语言"))
        language_row.addWidget(self.target_lang)
        options_layout.addRow(language_row)

        self.translate_check = QCheckBox("启用自动翻译")
        self.translate_check.setChecked(True)
        self.translate_check.toggled.connect(self._update_translation_options)
        options_layout.addRow(self.translate_check)
        self.asr_concurrency_spin = QSpinBox()
        self.asr_concurrency_spin.setRange(1, 16)
        self.asr_concurrency_spin.setValue(3)
        self.asr_concurrency_spin.setVisible(False)
        options_layout.addRow("ASR 并发请求", self.asr_concurrency_spin)
        self.asr_duration_label = QLabel("任务开始后读取媒体时长")
        self.asr_cost_label = QLabel("按 DeepSeek ASR 账单估算；不折算为 Token")
        self.asr_duration_label.setVisible(False)
        self.asr_cost_label.setVisible(False)
        options_layout.addRow("预计上传时长", self.asr_duration_label)
        options_layout.addRow("预计 ASR 费用", self.asr_cost_label)
        self.batch_spin = QSpinBox()
        self.batch_spin.setRange(1, 1000)
        self.batch_spin.setValue(30)
        self.batch_spin.setFixedWidth(84)
        options_layout.addRow("每批字幕数量", self.batch_spin)
        preview_row = QHBoxLayout()
        self.preview_check = QCheckBox("预览模式")
        self.preview_spin = QSpinBox()
        self.preview_spin.setRange(1, 100000)
        self.preview_spin.setValue(10)
        self.preview_spin.setEnabled(False)
        self.preview_check.toggled.connect(self.preview_spin.setEnabled)
        preview_row.addWidget(self.preview_check)
        preview_row.addWidget(QLabel("字幕数量"))
        preview_row.addWidget(self.preview_spin)
        preview_row.addStretch()
        options_layout.addRow(preview_row)
        options_section_layout.addWidget(options_group)
        root.addWidget(options_section)

        output_row = QHBoxLayout()
        output_title = QLabel("输出目录")
        output_title.setObjectName("sectionLabel")
        output_row.addWidget(output_title)
        self.output_directory = Path(load_output_directory())
        self.output_label = QLabel(str(self.output_directory))
        self.output_label.setObjectName("sectionLabel")
        self.output_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        output_row.addWidget(self.output_label, 1)
        choose_output = QPushButton("选择目录")
        choose_output.clicked.connect(self.choose_output_directory)
        output_row.addWidget(choose_output)
        open_output = QPushButton("打开目录")
        open_output.clicked.connect(self.open_output)
        output_row.addWidget(open_output)
        root.addLayout(output_row)

        progress_row = QHBoxLayout()
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress_label = QLabel("等待任务")
        self.progress_label.setObjectName("sectionLabel")
        progress_row.addWidget(self.progress, 1)
        progress_row.addWidget(self.progress_label)
        root.addLayout(progress_row)

        stats_row = QHBoxLayout()
        self.done_label, done_card = self._metric_card("已翻译字幕", "0")
        self.input_label, input_card = self._metric_card("输入 Token", "0")
        self.output_token_label, output_card = self._metric_card("输出 Token", "0")
        self.total_token_label, total_card = self._metric_card("累计 Token", "0")
        for card in (done_card, input_card, output_card, total_card):
            stats_row.addWidget(card, 1)
        stats_row.addStretch()
        root.addLayout(stats_row)

        log_header = QHBoxLayout()
        log_title = QLabel("运行日志")
        log_title.setObjectName("sectionTitle")
        log_header.addWidget(log_title)
        log_header.addStretch()
        copy_log = QPushButton("复制")
        clear_log = QPushButton("清空")
        copy_log.clicked.connect(self.copy_log)
        clear_log.clicked.connect(self.clear_log)
        log_header.addWidget(copy_log)
        log_header.addWidget(clear_log)
        log_header.setContentsMargins(0, 0, 0, 8)
        root.addLayout(log_header)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(2000)
        root.addWidget(self.log, 1)

        buttons = QHBoxLayout()
        self.start_button = QPushButton("开始任务")
        self.cancel_button = QPushButton("取消任务")
        self.cancel_button.setEnabled(False)
        self.start_button.clicked.connect(self._start_user_task)
        self.cancel_button.clicked.connect(self.cancel_task)
        buttons.addStretch()
        buttons.addWidget(self.start_button)
        buttons.addWidget(self.cancel_button)
        root.addLayout(buttons)
        self._build_media_page()

    def _build_media_page(self) -> None:
        self.media_page = QWidget()
        self.page_stack.addWidget(self.media_page)
        page = QVBoxLayout(self.media_page)
        page.setContentsMargins(0, 0, 0, 0)
        page.setSpacing(12)

        source_card = QFrame()
        source_card.setObjectName("functionCard")
        source_layout = QVBoxLayout(source_card)
        title = QLabel("视频来源")
        title.setObjectName("sectionTitle")
        source_layout.addWidget(title)
        url_row = QHBoxLayout()
        url_row.addWidget(QLabel("视频链接"))
        self.media_url_edit = QLineEdit()
        self.media_url_edit.setPlaceholderText("粘贴 YouTube 或 Bilibili 视频链接")
        self.media_paste_button = QPushButton("粘贴")
        self.media_paste_button.clicked.connect(lambda: self.media_url_edit.setText(QApplication.clipboard().text().strip()))
        self.media_info_button = QPushButton("获取视频信息")
        self.media_info_button.clicked.connect(self._start_media_info)
        url_row.addWidget(self.media_url_edit, 1)
        url_row.addWidget(self.media_paste_button)
        url_row.addWidget(self.media_info_button)
        source_layout.addLayout(url_row)
        self.media_info_label = QLabel("尚未获取视频信息")
        self.media_info_label.setWordWrap(True)
        self.media_info_label.setObjectName("sectionLabel")
        source_layout.addWidget(self.media_info_label)
        self.media_formats_label = QLabel("")
        self.media_formats_label.setWordWrap(True)
        self.media_formats_label.setObjectName("sectionLabel")
        source_layout.addWidget(self.media_formats_label)
        page.addWidget(source_card)

        settings_card = QFrame()
        settings_card.setObjectName("functionCard")
        settings = QFormLayout(settings_card)
        settings.setContentsMargins(16, 16, 16, 16)
        self.media_type_combo = QComboBox()
        self.media_type_combo.addItem("完整视频（视频 + 音频）", "video")
        self.media_type_combo.addItem("仅音频", "audio")
        self.media_type_combo.addItem("仅视频画面", "video_only")
        self.media_type_combo.currentIndexChanged.connect(self._update_media_options)
        self.media_quality_combo = QComboBox()
        self.media_quality_combo.addItem("最佳可用画质", "best")
        self.media_container_combo = QComboBox()
        self.media_container_combo.addItems(["MP4", "MKV", "WebM"])
        self.media_audio_combo = QComboBox()
        for label, code in [("原始格式", "original"), ("MP3", "mp3"), ("M4A", "m4a"), ("WAV", "wav"), ("FLAC", "flac"), ("OPUS", "opus")]:
            self.media_audio_combo.addItem(label, code)
        settings.addRow("下载类型", self.media_type_combo)
        self.media_quality_row = QLabel("视频清晰度")
        self.media_container_row = QLabel("视频输出格式")
        self.media_audio_row = QLabel("音频输出格式")
        settings.addRow(self.media_quality_row, self.media_quality_combo)
        settings.addRow(self.media_container_row, self.media_container_combo)
        settings.addRow(self.media_audio_row, self.media_audio_combo)
        page.addWidget(settings_card)

        self.media_output_directory = load_media_output_directory()
        output_row = QHBoxLayout()
        media_output_title = QLabel("媒体输出目录")
        if not media_output_directory_is_custom() and self.media_output_directory != media_output_dir():
            media_output_title.setToolTip("程序根目录不可写，已回退到用户 Downloads\\POMELO")
            media_output_title.setText("媒体输出目录（已回退）")
        media_output_title.setObjectName("mediaOutputTitle")
        output_row.addWidget(media_output_title)
        self.media_output_label = QLineEdit(str(self.media_output_directory))
        self.media_output_label.setObjectName("mediaOutputPath")
        self.media_output_label.setReadOnly(True)
        self.media_output_label.setToolTip(str(self.media_output_directory))
        self.media_output_label.setCursorPosition(0)
        output_row.addWidget(self.media_output_label, 1)
        choose_media_output = QPushButton("选择目录")
        choose_media_output.clicked.connect(self.choose_media_output_directory)
        open_media_output = QPushButton("打开目录")
        open_media_output.clicked.connect(self.open_media_output)
        output_row.addWidget(choose_media_output)
        output_row.addWidget(open_media_output)
        copy_media_output = QPushButton("复制路径")
        copy_media_output.clicked.connect(self.copy_media_output_path)
        reset_media_output = QPushButton("恢复默认")
        reset_media_output.clicked.connect(self.reset_media_output_directory)
        output_row.addWidget(copy_media_output)
        output_row.addWidget(reset_media_output)
        page.addLayout(output_row)

        progress_row = QHBoxLayout()
        self.media_progress = QProgressBar()
        self.media_progress.setRange(0, 100)
        self.media_progress.setValue(0)
        self.media_progress_label = QLabel("等待下载")
        self.media_progress_label.setObjectName("sectionLabel")
        progress_row.addWidget(self.media_progress, 1)
        progress_row.addWidget(self.media_progress_label)
        page.addLayout(progress_row)
        stats = QHBoxLayout()
        self.media_speed_label, speed_card = self._metric_card("下载速度", "—")
        self.media_downloaded_label, downloaded_card = self._metric_card("已下载", "0 B")
        self.media_total_label, total_card = self._metric_card("文件总大小", "未知")
        self.media_eta_label, eta_card = self._metric_card("预计剩余时间", "未知")
        for card in (speed_card, downloaded_card, total_card, eta_card):
            stats.addWidget(card, 1)
        page.addLayout(stats)
        self.media_log = QPlainTextEdit()
        self.media_log.setReadOnly(True)
        self.media_log.setMaximumBlockCount(2000)
        page.addWidget(self.media_log, 1)
        buttons = QHBoxLayout()
        self.media_start_button = QPushButton("开始下载")
        self.media_cancel_button = QPushButton("取消下载")
        self.media_cancel_button.setEnabled(False)
        self.media_start_button.clicked.connect(self._start_media_download)
        self.media_cancel_button.clicked.connect(self.cancel_task)
        buttons.addStretch()
        buttons.addWidget(self.media_start_button)
        buttons.addWidget(self.media_cancel_button)
        page.addLayout(buttons)
        self._update_media_options(self.media_type_combo.currentIndex())

    def _build_sidebar(self, outer: QHBoxLayout) -> None:
        sidebar = QWidget()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(210)
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(14, 18, 14, 14)
        brand_icon = QLabel()
        brand_icon.setObjectName("sidebarBrandIcon")
        brand_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        brand_icon.setFixedSize(76, 76)
        brand_icon.setPixmap(pomelo_icon().pixmap(QSize(68, 68)))
        layout.addWidget(brand_icon, 0, Qt.AlignmentFlag.AlignHCenter)
        brand = QLabel("POMELO")
        brand.setObjectName("sidebarBrand")
        layout.addWidget(brand)
        layout.addSpacing(18)
        youtube = QPushButton("▶  YouTube 字幕下载")
        local = QPushButton("▣  本地 SRT 翻译")
        asr = QPushButton("◉  语音识别（ASR）")
        media = QPushButton("⬇  音视频下载")
        api = QPushButton("⚙  API 设置")
        appearance = QPushButton("✦  个性化设置")
        for button in (youtube, local, asr, media, api, appearance):
            button.setObjectName("navButton")
            button.setCheckable(True)
            layout.addWidget(button)
        cookies = QPushButton("🔐  Cookie 管理")
        cookies.setObjectName("navButton")
        cookies.setCheckable(False)
        layout.insertWidget(layout.count() - 1, cookies)
        youtube.setChecked(True)
        youtube.clicked.connect(lambda: self.mode_combo.setCurrentIndex(0))
        local.clicked.connect(lambda: self.mode_combo.setCurrentIndex(1))
        asr.clicked.connect(lambda: self.mode_combo.setCurrentIndex(2))
        media.clicked.connect(lambda: self.mode_combo.setCurrentIndex(3))
        api.clicked.connect(self.open_settings)
        cookies.clicked.connect(self.open_cookie_manager)
        appearance.clicked.connect(self.open_personalization)
        self.nav_youtube = youtube
        self.nav_local = local
        self.nav_asr = asr
        self.nav_media = media
        self.nav_buttons = (youtube, local, asr, media, api, cookies, appearance)
        layout.addStretch()
        tip = QLabel("背景、主题和任务设置\n都保存在本机")
        tip.setObjectName("sidebarTip")
        layout.addWidget(tip)
        outer.addWidget(sidebar)
        self.sidebar = sidebar

    @staticmethod
    def _metric_card(title: str, value: str) -> tuple[QLabel, QFrame]:
        card = QFrame()
        card.setObjectName("metricCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(12, 8, 12, 8)
        caption = QLabel(title)
        caption.setObjectName("metricCaption")
        value_label = QLabel(value)
        value_label.setObjectName("metricValue")
        layout.addWidget(caption)
        layout.addWidget(value_label)
        return value_label, card

    def apply_appearance(self, values: dict[str, object]) -> None:
        self.appearance = values.copy()
        self.background.set_appearance(values)
        background_only = bool(values.get("background_only", False))
        self.sidebar.setVisible(not background_only)
        self.content_root.setVisible(not background_only)
        text, muted, field = "#183C30", "#48685B", "#FFFFFF"
        panel, nav_base, log_base = "255, 255, 255", "20, 30, 26", "255, 255, 255"
        accent = QColor(str(values.get("accent_color", "#33DD99"))).name()
        button_color = "#33DD99"
        alpha = int(255 * int(values.get("panel_opacity", 82)) / 100)
        nav_alpha = int(255 * int(values.get("nav_opacity", 92)) / 100)
        log_alpha = int(255 * int(values.get("log_opacity", 88)) / 100)
        self.setStyleSheet(
            f"QWidget {{ font-size: 14px; }} QWidget#contentRoot {{ color: #FFFFFF; }}"
            f"QDialog {{ background: #F4FFF9; color: {text}; }} QWidget#contentRoot {{ background: transparent; }} QFrame#functionCard {{ background: rgba({panel}, {alpha}); border: 1px solid rgba(51,221,153,90); border-radius: 14px; }}"
            f"QLineEdit, QComboBox, QSpinBox, QPlainTextEdit {{ background: {field}; color: {text}; border: 1px solid rgba(51,221,153,90); border-radius: 8px; padding: 7px; }}"
            "QLineEdit#mediaOutputPath { background: #FFFFFF; color: #183C30; selection-background-color: #33DD99; } QLabel#mediaOutputTitle { color: #F5F5F5; font-weight: 600; }"
            f"QPushButton {{ background: {button_color}; color: #183C30; border: 0; border-radius: 9px; padding: 9px 16px; }}"
            "QPushButton:hover { background: #29C587; } QPushButton:pressed { background: #22AA74; } QPushButton:disabled { background: #B8E8D3; color: #48685B; }"
            f"QPushButton#navButton {{ background: transparent; color: #D8F5E9; text-align: left; padding: 12px; border-radius: 9px; }}"
            f"QPushButton#navButton:hover, QPushButton#navButton:checked {{ background: rgba(51,221,153,55); color: #FFFFFF; }}"
            f"QPlainTextEdit {{ background: rgba({log_base}, {log_alpha}); }}"
            f"QProgressBar {{ background: rgba({panel}, {alpha}); border: 0; border-radius: 7px; text-align: center; padding: 1px; }}"
            f"QProgressBar::chunk {{ background: {accent}; border-radius: 6px; }}"
            f"QCheckBox {{ color: {text}; spacing: 8px; padding: 4px; }} QCheckBox::indicator {{ width: 18px; height: 18px; border-radius: 9px; border: 1px solid {muted}; }}"
            f"QCheckBox::indicator:checked {{ background: {accent}; border: 1px solid {accent}; }} QSlider::groove:horizontal {{ height: 5px; background: rgba(150,170,200,70); border-radius: 3px; }} QSlider::handle:horizontal {{ width: 16px; margin: -6px 0; border-radius: 8px; background: {accent}; }}"
            f"#sidebar {{ background: rgba({nav_base}, {nav_alpha}); border-radius: 18px; }}"
            f"QFrame#metricCard {{ background: rgba({panel}, {alpha}); border: 1px solid rgba(255,255,255,24); border-radius: 11px; }}"
            f"#sectionTitle {{ color: #FFFFFF; font-size: 16px; font-weight: 600; padding: 0; }} #sectionLabel {{ color: #FFFFFF; }} QFrame#functionCard QLabel, QFrame#functionCard QCheckBox {{ color: #183C30; }} #sidebarBrand {{ color: {accent}; font-size: 25px; font-weight: 700; }} #sidebarTip {{ color: #DCE8E2; font-size: 12px; }}"
            f"#metricCaption {{ color: {muted}; font-size: 12px; }} #metricValue {{ color: #16855B; font-size: 19px; font-weight: 600; }}"
        )

    def _update_mode(self, index: int) -> None:
        local = index == 1
        asr = index == 2
        media = index == 3
        self.nav_youtube.setChecked(index == 0)
        self.nav_local.setChecked(local)
        self.nav_asr.setChecked(asr)
        self.nav_media.setChecked(media)
        self.page_stack.setCurrentWidget(self.media_page if media else self.legacy_page)
        self.media_progress.setRange(0, 100)
        self.media_progress.setValue(0)
        self.media_progress_label.setText("等待下载")
        self.media_speed_label.setText("—")
        self.media_downloaded_label.setText("0 B")
        self.media_total_label.setText("未知")
        self.media_eta_label.setText("未知")
        self.browse_button.setVisible(local or (asr and self.asr_source_type.currentIndex() == 2))
        self.paste_button.setVisible(not local and not asr)
        self.asr_source_type.setVisible(asr)
        self.asr_preview_combo.setVisible(asr)
        self.asr_concurrency_spin.setVisible(asr)
        self.asr_duration_label.setVisible(asr)
        self.asr_cost_label.setVisible(asr)
        self.translate_check.setChecked(True if local else self.translate_check.isChecked())
        self.translate_check.setEnabled(not local and not media)
        if local:
            self.source_edit.setPlaceholderText("选择已有 SRT 文件")
        elif asr:
            self.source_edit.setPlaceholderText("输入 YouTube / Bilibili URL，或选择本地媒体文件")
        elif media:
            self.source_edit.setPlaceholderText("输入 YouTube / Bilibili 视频 URL")
        else:
            self.source_edit.setPlaceholderText("输入 YouTube URL")

    def _update_asr_source(self, index: int) -> None:
        if self.mode_combo.currentIndex() == 2:
            local = index == 2
            self.browse_button.setVisible(local)
            self.paste_button.setVisible(False)
            self.source_edit.setPlaceholderText("选择本地音频或视频文件" if local else "输入视频 URL")

    def _update_media_options(self, index: int) -> None:
        audio_only = index == 1
        video_only = index == 2
        video_options = not audio_only
        self.media_quality_row.setVisible(video_options)
        self.media_quality_combo.setVisible(video_options)
        self.media_container_row.setVisible(not audio_only and not video_only)
        self.media_container_combo.setVisible(not audio_only and not video_only)
        self.media_audio_row.setVisible(audio_only)
        self.media_audio_combo.setVisible(audio_only)

    def _update_translation_options(self, enabled: bool) -> None:
        self.batch_spin.setEnabled(enabled)
        self.preview_check.setEnabled(enabled)
        self.preview_spin.setEnabled(enabled and self.preview_check.isChecked())

    def choose_srt(self) -> None:
        if self.mode_combo.currentIndex() == 2:
            path, _ = QFileDialog.getOpenFileName(self, "选择音频或视频文件", str(PROJECT_DIR), "媒体文件 (*.wav *.ogg *.opus *.mp3 *.m4a *.mp4 *.mkv *.webm);;所有文件 (*.*)")
        else:
            path, _ = QFileDialog.getOpenFileName(self, "选择 SRT 文件", str(PROJECT_DIR), "字幕文件 (*.srt)")
        if path:
            self.source_edit.setText(path)

    def paste_source(self) -> None:
        self.source_edit.setText(QApplication.clipboard().text().strip())

    def choose_output_directory(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "选择字幕输出目录", str(self.output_directory))
        if path:
            self.output_directory = Path(path)
            self.output_label.setText(str(self.output_directory))
            save_output_directory(str(self.output_directory))

    def choose_media_output_directory(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "选择媒体输出目录", str(self.media_output_directory))
        if path:
            self._set_media_output_directory(Path(path), custom=True)

    def _set_media_output_directory(self, path: Path, *, custom: bool) -> None:
        actual = ensure_media_output_dir(path)
        self.media_output_directory = actual
        self.media_output_label.setText(str(actual))
        self.media_output_label.setToolTip(str(actual))
        self.media_output_label.setCursorPosition(0)
        save_media_output_directory(str(actual), custom=custom)

    def copy_media_output_path(self) -> None:
        QApplication.clipboard().setText(str(self.media_output_directory))

    def reset_media_output_directory(self) -> None:
        self._set_media_output_directory(Path(media_output_dir()), custom=False)

    def open_media_output(self) -> None:
        self.media_output_directory = ensure_media_output_dir(self.media_output_directory)
        self.media_output_label.setText(str(self.media_output_directory))
        self.media_output_label.setToolTip(str(self.media_output_directory))
        if sys.platform == "win32":
            os.startfile(str(self.media_output_directory))  # type: ignore[attr-defined]
        else:
            QProcess.startDetached("xdg-open", [str(self.media_output_directory)])

    def open_output(self) -> None:
        self.output_directory.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(str(self.output_directory))  # type: ignore[attr-defined]
        else:
            QProcess.startDetached("xdg-open", [str(self.output_directory)])

    def open_settings(self) -> None:
        SettingsDialog(self).exec()

    def open_cookie_manager(self) -> None:
        CookieDialog(self).exec()

    def open_personalization(self) -> None:
        if self.personalization_dialog is not None:
            self.personalization_dialog.raise_()
            self.personalization_dialog.activateWindow()
            return
        dialog = PersonalizationDialog(self)
        dialog.preview_requested.connect(self.apply_appearance)
        dialog.finished.connect(self._personalization_closed)
        self.personalization_dialog = dialog
        dialog.show()

    def _personalization_closed(self, _result: int) -> None:
        if _result != int(QDialog.DialogCode.Accepted):
            self.apply_appearance(load_appearance())
        self.personalization_dialog = None

    def build_arguments(self) -> list[str]:
        if self.mode_combo.currentIndex() == 3:
            url = self.media_url_edit.text().strip()
            platform = MediaDownloader.detect_platform(url)
            arguments = [
                "--url", url,
                "--output-dir", str(self.media_output_directory),
                "--download-type", str(self.media_type_combo.currentData()),
                "--video-quality", str(self.media_quality_combo.currentData() or "best"),
                "--video-container", self.media_container_combo.currentText().lower(),
                "--audio-format", str(self.media_audio_combo.currentData() or "original"),
            ]
            cookie = bilibili_cookie_path() if platform == "bilibili" else cookie_path()
            if cookie.is_file():
                arguments.extend(["--cookie-file", str(cookie)])
            if self._media_info_only:
                arguments.append("--info-only")
            return arguments
        source = self.source_edit.text().strip()
        source_language = self._language_code(self.source_lang)
        target_language = self._language_code(self.target_lang)
        if self.mode_combo.currentIndex() == 2:
            local = self.asr_source_type.currentIndex() == 2
            arguments = [str(CLI_PATH), "--asr", "--output-dir", str(self.output_directory), "--asr-concurrency", str(self.asr_concurrency_spin.value())]
            if local:
                arguments.extend(["--input-file", source])
            else:
                arguments.insert(1, source)
                if self.asr_source_type.currentIndex() == 1:
                    bilibili = bilibili_cookie_path()
                    if bilibili.exists():
                        arguments.extend(["--bilibili-cookies", str(bilibili)])
            preview = self.asr_preview_combo.currentData()
            if isinstance(preview, int) and preview > 0:
                arguments.extend(["--asr-preview", str(preview)])
            if self.translate_check.isChecked():
                arguments.extend(["--translate", "--target-lang", target_language])
        elif self.mode_combo.currentIndex() == 1:
            arguments = [str(CLI_PATH), "--translate-only", source, "--target-lang", target_language, "--batch-size", str(self.batch_spin.value()), "--output-dir", str(self.output_directory)]
        else:
            arguments = [str(CLI_PATH), source, "--lang", source_language, "--output-dir", str(self.output_directory)]
            cookies = cookie_path()
            if self._use_cookie_for_current_task and cookies.exists():
                arguments.extend(["--cookies", str(cookies)])
            if self.translate_check.isChecked():
                arguments.extend(["--translate", "--target-lang", target_language, "--batch-size", str(self.batch_spin.value())])
        if self.mode_combo.currentIndex() not in (2, 3) and self.preview_check.isChecked() and self.translate_check.isChecked():
            arguments.extend(["--preview", str(self.preview_spin.value())])
        return arguments

    def _start_user_task(self) -> None:
        self._auth_retry_attempted = False
        self._use_cookie_for_current_task = False
        self._media_info_only = False
        self.start_task()

    def _start_media_info(self) -> None:
        if not self.media_url_edit.text().strip():
            QMessageBox.warning(self, "缺少视频链接", "请先输入 YouTube 或 Bilibili 视频链接。")
            return
        self._media_info_only = True
        self.start_task()

    def _start_media_download(self) -> None:
        self._media_info_only = False
        self.start_task()

    @staticmethod
    def _language_code(combo: QComboBox) -> str:
        return str(combo.currentData() or combo.currentText().strip())

    def start_task(self) -> None:
        if self.process and self.process.state() != QProcess.ProcessState.NotRunning:
            return
        media_task = self.mode_combo.currentIndex() == 3
        source = self.media_url_edit.text().strip() if media_task else self.source_edit.text().strip()
        if not source:
            QMessageBox.warning(self, "缺少输入", "请输入 YouTube URL 或选择 SRT 文件。")
            return
        if not media_task and self.mode_combo.currentIndex() in (1, 2) and not Path(source).is_file() and (self.mode_combo.currentIndex() == 1 or self.asr_source_type.currentIndex() == 2):
            QMessageBox.warning(self, "文件不存在", "请选择有效的 SRT 文件。")
            return
        if not media_task and self.mode_combo.currentIndex() == 0 and not self.source_lang.currentText().strip():
            QMessageBox.warning(self, "缺少源语言", "请输入源语言代码。")
            return
        if media_task:
            try:
                actual = ensure_media_output_dir(self.media_output_directory)
                if actual != self.media_output_directory:
                    self.media_output_directory = actual
                    self.media_output_label.setText(str(actual))
                    self.media_output_label.setToolTip(str(actual))
            except OSError as error:
                QMessageBox.critical(self, "媒体输出目录不可用", str(error))
                return
        try:
            program, arguments = self._process_command()
        except FileNotFoundError as error:
            QMessageBox.critical(self, "POMELO Worker 缺失", str(error))
            return
        self.log.clear()
        if media_task:
            self.media_log.clear()
        self._reset_output_decoders()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress_label.setText("任务运行中")
        if media_task:
            self.media_progress.setRange(0, 0)
            self.media_progress_label.setText("正在获取视频信息" if self._media_info_only else "正在准备下载")
            self.media_speed_label.setText("—")
            self.media_downloaded_label.setText("0 B")
            self.media_total_label.setText("未知")
            self.media_eta_label.setText("未知")
        self._set_running(True)
        self.process = QProcess(self)
        self.process.setWorkingDirectory(str(bundle_dir()))
        self.process.setProcessChannelMode(QProcess.ProcessChannelMode.SeparateChannels)
        self.process.setProcessEnvironment(self._task_environment())
        self.process.readyReadStandardOutput.connect(self.read_stdout)
        self.process.readyReadStandardError.connect(self.read_stderr)
        self.process.started.connect(lambda: self.append_log("任务已启动。"))
        self.process.finished.connect(self.process_finished)
        self.process.errorOccurred.connect(lambda error: self.append_log(f"进程错误：{error.name}"))
        self.process.start(program, arguments)

    def _process_command(self) -> tuple[str, list[str]]:
        arguments = self.build_arguments()
        mode = self.mode_combo.currentIndex()
        task_type = {0: "subtitle_download", 1: "translate_only", 2: "asr", 3: "media_download"}[mode]
        worker_args = ["--task", task_type, *(arguments if mode == 3 else arguments[1:])]
        if is_frozen():
            executable = worker_path()
            if not executable.exists():
                raise FileNotFoundError(f"找不到 POMELO Worker：{executable}")
            return str(executable), worker_args
        return sys.executable, [str(PROJECT_DIR / "worker.py"), *worker_args]

    @staticmethod
    def _task_environment() -> QProcessEnvironment:
        environment = QProcessEnvironment.systemEnvironment()
        environment.insert("PYTHONIOENCODING", "utf-8")
        environment.insert("PYTHONUTF8", "1")
        environment.insert("PYTHONUNBUFFERED", "1")
        return environment

    def cancel_task(self) -> None:
        if not self.process or self.process.state() == QProcess.ProcessState.NotRunning:
            return
        self.append_log("正在安全取消任务……")
        self.cancel_button.setEnabled(False)
        self.media_cancel_button.setEnabled(False)
        self.process.terminate()
        if not self.process.waitForFinished(1500):
            self.process.kill()

    def read_stdout(self) -> None:
        if self.process:
            self._decode_process_bytes(bytes(self.process.readAllStandardOutput()), "stdout")

    def read_stderr(self) -> None:
        if self.process:
            self._decode_process_bytes(bytes(self.process.readAllStandardError()), "stderr")

    def _reset_output_decoders(self) -> None:
        """为每次任务建立独立的 UTF-8 解码器和日志行缓冲。"""
        decoder_factory = codecs.getincrementaldecoder("utf-8")
        self._stdout_decoder = decoder_factory(errors="replace")
        self._stderr_decoder = decoder_factory(errors="replace")
        self._stdout_buffer = ""
        self._stderr_buffer = ""

    def _decode_process_bytes(self, data: bytes, channel: str, final: bool = False) -> None:
        decoder = self._stdout_decoder if channel == "stdout" else self._stderr_decoder
        text = decoder.decode(data, final=final)
        self._consume_chunk(text, channel, final=final)

    def _consume_chunk(self, text: str, channel: str, final: bool = False) -> None:
        if channel == "stdout":
            self._stdout_buffer += text
            complete_lines = self._stdout_buffer.split("\n")
            if final:
                self._stdout_buffer = ""
            else:
                self._stdout_buffer = complete_lines.pop()
        else:
            self._stderr_buffer += text
            complete_lines = self._stderr_buffer.split("\n")
            if final:
                self._stderr_buffer = ""
            else:
                self._stderr_buffer = complete_lines.pop()
        for line in complete_lines:
            self.consume_output(line.rstrip("\r"))

    def _flush_output(self) -> None:
        self._decode_process_bytes(b"", "stdout", final=True)
        self._decode_process_bytes(b"", "stderr", final=True)

    def _consume_progress_event(self, event: dict[str, object]) -> None:
        phase = str(event.get("phase"))
        status = str(event.get("status", "running"))
        if self.mode_combo.currentIndex() == 3:
            self._consume_media_event(phase, status, event)
            return
        labels = {
            "info": "正在获取视频信息",
            "download": "正在下载字幕",
            "merge": "正在合并或转换媒体",
            "translation": "正在翻译字幕",
            "asr": "正在识别音频",
            "output": "正在合成并保存字幕",
            "complete": "完成",
            "failed": "已停止 / 失败",
            "cancelled": "已取消",
        }
        self.progress_label.setText(labels.get(phase, phase))
        if phase in {"info", "download", "output"} and "percent" not in event:
            self.progress.setRange(0, 0)
        elif phase == "asr":
            total = int(event.get("total", 0) or 0)
            done = int(event.get("done", 0) or 0)
            if total > 0:
                self.progress.setRange(0, total)
                self.progress.setValue(min(done, total))
                self.progress_label.setText(f"ASR {done}/{total}")
                self.done_label.setText(f"已完成片段：{done}/{total}")
        elif phase == "translation":
            total = int(event.get("total", 0) or 0)
            done = int(event.get("done", 0) or 0)
            if total > 0:
                self.progress.setRange(0, total)
                self.progress.setValue(min(done, total))
                self.done_label.setText(f"已翻译：{done}/{total}")
            for key, widget, label in (("input_tokens", self.input_label, "输入 Token"), ("output_tokens", self.output_token_label, "输出 Token"), ("total_tokens", self.total_token_label, "累计 Token")):
                if key in event:
                    widget.setText(f"{label}：{int(event[key])}")
        elif "percent" in event:
            percent = max(0, min(100, float(event["percent"])))
            self.progress.setRange(0, 100)
            self.progress.setValue(int(percent))
        if phase == "complete" and status == "success":
            self.progress.setRange(0, 100)
            self.progress.setValue(100)

    @staticmethod
    def _format_bytes(value: object) -> str:
        try:
            amount = float(value or 0)
        except (TypeError, ValueError):
            return "未知"
        if amount <= 0:
            return "0 B"
        units = ("B", "KB", "MB", "GB", "TB")
        for unit in units:
            if amount < 1024 or unit == units[-1]:
                return f"{amount:.1f} {unit}"
            amount /= 1024
        return "未知"

    def _consume_media_event(self, phase: str, status: str, event: dict[str, object]) -> None:
        labels = {
            "info": "正在获取视频信息",
            "download": "正在下载" + ("音频流" if event.get("stream") == "audio" else "视频流"),
            "merge": "正在合并或转换格式",
            "media_info": "视频信息已获取",
            "complete": "下载完成",
            "failed": "下载失败",
            "cancelled": "已取消下载",
        }
        self.media_progress_label.setText(labels.get(phase, phase))
        if phase == "media_info" and status == "success":
            self._media_info = event
            self.media_info_label.setText(
                f"{event.get('title', '未知标题')} · {event.get('uploader', '未知作者')} · "
                f"{event.get('platform', '未知平台')} · {event.get('duration_text', '未知时长')}"
            )
            heights = event.get("heights", [])
            current = self.media_quality_combo.currentData()
            self.media_quality_combo.clear()
            self.media_quality_combo.addItem("最佳可用画质", "best")
            if isinstance(heights, list):
                available_heights = sorted((int(h) for h in heights), reverse=True)
                for height in available_heights:
                    self.media_quality_combo.addItem(f"{height}p", f"{height}p")
                preferred = 1080 if 1080 in available_heights else max(
                    (height for height in available_heights if height < 1080),
                    default=max(available_heights, default=0),
                )
                if preferred:
                    preferred_code = f"{preferred}p"
                    self.media_quality_combo.setCurrentIndex(self.media_quality_combo.findData(preferred_code))
                    if preferred != 1080:
                        self.media_info_label.setText(
                            self.media_info_label.text() + f" · 源无 1080p，默认选择可用的 {preferred}p"
                        )
            formats = event.get("formats", [])
            summary = []
            if isinstance(formats, list):
                for item in formats:
                    if not isinstance(item, dict):
                        continue
                    bits = [str(item.get("ext") or "")]
                    if item.get("height"):
                        bits.append(f"{item['height']}p")
                    if item.get("fps"):
                        bits.append(f"{item['fps']}fps")
                    if item.get("vcodec") not in (None, "none"):
                        bits.append(str(item["vcodec"]))
                    if item.get("acodec") not in (None, "none"):
                        bits.append(str(item["acodec"]))
                    size = item.get("filesize")
                    if size:
                        bits.append(self._format_bytes(size))
                    summary.append(" / ".join(bits))
            self.media_formats_label.setText("可用格式：" + ("；".join(summary[:12]) or "格式详情未知"))
        elif phase == "download":
            self.media_downloaded_label.setText(self._format_bytes(event.get("downloaded_bytes")))
            self.media_total_label.setText(self._format_bytes(event.get("total_bytes")) if event.get("total_bytes") else "未知")
            speed = event.get("speed")
            self.media_speed_label.setText(f"{self._format_bytes(speed)}/s" if speed else "—")
            eta = event.get("eta")
            self.media_eta_label.setText(f"{int(eta)} 秒" if isinstance(eta, (int, float)) else "未知")
            if event.get("percent") is not None:
                self.media_progress.setRange(0, 100)
                self.media_progress.setValue(int(max(0, min(100, float(event["percent"])))))
            else:
                self.media_progress.setRange(0, 0)
        elif phase in {"info", "merge"}:
            self.media_progress.setRange(0, 0)
        elif phase == "complete" and status == "success":
            self.media_progress.setRange(0, 100)
            self.media_progress.setValue(100)
        message = str(event.get("message") or "")
        if message:
            self.media_log.appendPlainText(message)

    def consume_output(self, text: str) -> None:
        for line in text.splitlines():
            if not line:
                continue
            if self.mode_combo.currentIndex() == 3:
                self.media_log.appendPlainText(line)
            else:
                self.append_log(line)
            event = parse_progress_event(line)
            if event:
                self._consume_progress_event(event)
                continue
            progress = parse_progress_line(line)
            if progress:
                total = int(progress["total"])
                done = int(progress["done"])
                self.progress.setRange(0, total)
                self.progress.setValue(done)
                self.progress_label.setText(f"{float(progress['percent']):.1f}%")
                self.done_label.setText(f"已翻译：{done}/{total}")
                self.input_label.setText(f"输入 Token：{progress['input']}")
                self.output_token_label.setText(f"输出 Token：{progress['output']}")
                self.total_token_label.setText(f"累计 Token：{progress['total_tokens']}")
            asr_progress = parse_asr_progress_line(line)
            if asr_progress:
                total = int(asr_progress["total"])
                done = int(asr_progress["done"])
                self.progress.setRange(0, total)
                self.progress.setValue(done)
                self.progress_label.setText(f"ASR {done}/{total}")
                self.done_label.setText(f"已完成片段：{done}/{total}")
                self.input_label.setText(f"上传音频：{asr_progress['uploaded_duration_ms'] / 1000:.1f} 秒")
                self.asr_duration_label.setText(f"已提交 {asr_progress['uploaded_duration_ms'] / 1000:.1f} 秒音频")
                self.output_token_label.setText("ASR 费用：按 DeepSeek 账单")
                self.total_token_label.setText("翻译 Token：与 ASR 分开统计")

    def _authentication_intercepted(self) -> bool:
        message = self.log.toPlainText().lower()
        markers = ("sign in to confirm", "sign in to verify", "confirm you're not a bot", "login required", "authentication required", "身份验证", "需要登录")
        return any(marker in message for marker in markers)

    def _retry_with_cookie(self) -> None:
        self._use_cookie_for_current_task = True
        self.start_task()

    def process_finished(self, exit_code: int, _exit_status: QProcess.ExitStatus) -> None:
        self.read_stdout()
        self.read_stderr()
        self._flush_output()
        self._set_running(False)
        if self.mode_combo.currentIndex() == 3:
            if self._media_info_only:
                self._media_info_only = False
                self.media_progress_label.setText("视频信息已获取" if exit_code == 0 else "获取视频信息失败")
            elif exit_code != 0:
                self.media_progress_label.setText("下载已取消或失败")
            self.media_info_button.setEnabled(True)
            self.media_paste_button.setEnabled(True)
            return
        if exit_code != 0 and self._authentication_intercepted() and not self._auth_retry_attempted:
            self._auth_retry_attempted = True
            if has_cookie_file():
                choice = QMessageBox.question(
                    self,
                    "需要 YouTube 身份验证",
                    "匿名访问被 YouTube 拦截。是否经你授权，使用已导入 Cookie 重试一次？\n\nCookie 失效时请重新导出；本次不会无限重试。",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.Yes,
                )
                if choice == QMessageBox.StandardButton.Yes:
                    self.progress_label.setText("正在使用已授权 Cookie 重试（仅一次）")
                    QTimer.singleShot(0, self._retry_with_cookie)
                    return
            else:
                QMessageBox.information(
                    self,
                    "需要 Cookie",
                    "YouTube 要求身份验证。请打开左侧“Cookie 管理”，导入 Netscape 格式 Cookie 后重试。\n\n官方教程：https://github.com/yt-dlp/yt-dlp/wiki/FAQ#how-do-i-pass-cookies-to-yt-dlp",
                )
        if exit_code == 0:
            self.progress_label.setText("完成")
            self.append_log("任务完成。")
        else:
            self.progress_label.setText("已停止 / 失败")
            self.append_log(f"任务结束，退出码：{exit_code}")

    def _set_running(self, running: bool) -> None:
        self.start_button.setEnabled(not running)
        self.cancel_button.setEnabled(running)
        self.media_start_button.setEnabled(not running)
        self.media_cancel_button.setEnabled(running)
        self.media_info_button.setEnabled(not running)
        self.media_paste_button.setEnabled(not running)
        self.mode_combo.setEnabled(not running)
        self.source_edit.setEnabled(not running)
        self.media_url_edit.setEnabled(not running)
        for button in self.nav_buttons:
            button.setEnabled(not running)

    def append_log(self, text: str) -> None:
        self.log.appendPlainText(text)

    def copy_log(self) -> None:
        QApplication.clipboard().setText(self.log.toPlainText())

    def clear_log(self) -> None:
        self.log.clear()


def main() -> int:
    set_windows_app_user_model_id()
    app = QApplication(sys.argv)
    app.setApplicationName("POMELO")
    app.setOrganizationName(APP_ORGANIZATION)
    app.setWindowIcon(pomelo_icon())
    app.setFont(QFont("Microsoft YaHei UI", 10))
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
