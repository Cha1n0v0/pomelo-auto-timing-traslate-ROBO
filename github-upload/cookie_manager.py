"""Local, non-exporting management of Netscape-format YouTube cookies."""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

from app_paths import bilibili_cookie_path, cookie_path, user_data_dir

MAX_COOKIE_FILE_BYTES = 10 * 1024 * 1024


def validate_netscape_cookie_file(source: Path) -> tuple[bool, str]:
    """Validate structure without exposing cookie values."""
    try:
        if not source.is_file():
            return False, "找不到 Cookie 文件。"
        if source.stat().st_size > MAX_COOKIE_FILE_BYTES:
            return False, "Cookie 文件过大，无法导入。"
        text = source.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        return False, "Cookie 文件无法读取，请重新导出 Netscape 格式文件。"
    rows = [line for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]
    if not rows:
        return False, "Cookie 文件为空，请重新导出 Netscape 格式文件。"
    for row in rows:
        fields = row.split("\t")
        if len(fields) != 7 or not fields[0].strip():
            return False, "Cookie 文件不是有效的 Netscape 格式。"
        if fields[1] not in {"TRUE", "FALSE"} or fields[3] not in {"TRUE", "FALSE"}:
            return False, "Cookie 文件不是有效的 Netscape 格式。"
        try:
            int(fields[4])
        except ValueError:
            return False, "Cookie 文件不是有效的 Netscape 格式。"
    return True, ""


def _install_cookie_file(source: Path, target: Path) -> Path:
    valid, reason = validate_netscape_cookie_file(source)
    if not valid:
        raise ValueError(reason)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(prefix="cookies-", suffix=".tmp", dir=target.parent)
    os.close(fd)
    temporary = Path(temporary_name)
    try:
        shutil.copyfile(source, temporary)
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return target


def install_cookie_file(source: Path) -> Path:
    return _install_cookie_file(source, cookie_path())


def install_bilibili_cookie_file(source: Path) -> Path:
    return _install_cookie_file(source, bilibili_cookie_path())


def clear_cookie_file() -> None:
    cookie_path().unlink(missing_ok=True)


def clear_bilibili_cookie_file() -> None:
    bilibili_cookie_path().unlink(missing_ok=True)


def has_cookie_file() -> bool:
    return cookie_path().is_file()


def has_bilibili_cookie_file() -> bool:
    return bilibili_cookie_path().is_file()


def cookie_storage_description() -> str:
    return str(user_data_dir())
