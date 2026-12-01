"""Runtime paths shared by the development and packaged POMELO applications."""

from __future__ import annotations

import os
import sys
from pathlib import Path


APP_NAME = "POMELO"
PROJECT_DIR = Path(__file__).resolve().parent


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def bundle_dir() -> Path:
    """Return the directory containing the executable or project files."""
    return Path(sys.executable).resolve().parent if is_frozen() else PROJECT_DIR


def resource_dir() -> Path:
    root = bundle_dir()
    internal = root / "_internal"
    return internal if is_frozen() and internal.is_dir() else root


def icon_path(filename: str = "pomelo_icon.png") -> Path:
    """Return a bundled icon path in development and PyInstaller builds."""
    return resource_dir() / "assets" / filename


def app_user_model_id() -> str:
    return "POMELO.POMELO"


def set_windows_app_user_model_id() -> None:
    """Give Windows taskbar/Alt+Tab entries a stable POMELO identity."""
    if os.name != "nt":
        return
    import ctypes

    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_user_model_id())


def user_data_dir() -> Path:
    """Return a writable per-user directory, independent of the bundle location."""
    local_app_data = os.getenv("LOCALAPPDATA") or os.getenv("APPDATA")
    root = Path(local_app_data) if local_app_data else Path.home() / "AppData" / "Local"
    return root / APP_NAME


def default_output_dir() -> Path:
    return user_data_dir() / "subtitles" if is_frozen() else PROJECT_DIR / "subtitles"


def cookie_path() -> Path:
    # Cookie material must never be stored beside source files or the EXE.
    return user_data_dir() / "cookies.txt"


def bilibili_cookie_path() -> Path:
    """Bilibili Cookie storage is separate from the YouTube Cookie file."""
    return user_data_dir() / "bilibili-cookies.txt"


def env_path() -> Path:
    return user_data_dir() / ".env" if is_frozen() else PROJECT_DIR / ".env"


def translation_cache_dir() -> Path:
    return user_data_dir() / "translation_cache" if is_frozen() else PROJECT_DIR / "translation_cache"


def worker_path() -> Path:
    return bundle_dir() / "pomelo-worker.exe"


def runtime_dir() -> Path:
    return bundle_dir() / "runtime"
