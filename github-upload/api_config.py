"""Shared DeepSeek configuration loading for source and packaged runtimes."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from app_paths import env_path, is_frozen


@dataclass(frozen=True)
class ApiConfig:
    api_key: str
    base_url: str
    model: str
    source: str

    @property
    def key_configured(self) -> bool:
        return bool(self.api_key)


def _read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw_line in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key.startswith("export "):
            key = key[7:].strip()
        if key in {"DEEPSEEK_API_KEY", "DEEPSEEK_BASE_URL", "DEEPSEEK_MODEL"}:
            values[key] = value.strip().strip('"').strip("'")
    return values


def config_file_for(project_dir: Path | None = None) -> Path:
    """Return the supported user config file for this runtime."""
    if is_frozen():
        return env_path()
    candidate = (project_dir or env_path().parent) / ".env"
    return candidate if candidate.exists() else env_path()


def load_api_config(project_dir: Path | None = None) -> ApiConfig:
    path = config_file_for(project_dir)
    file_values = _read_env_file(path)
    # GUI-saved file values win over stale inherited process variables.
    api_key = file_values.get("DEEPSEEK_API_KEY") or os.getenv("DEEPSEEK_API_KEY", "")
    base_url = file_values.get("DEEPSEEK_BASE_URL") or os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
    model = file_values.get("DEEPSEEK_MODEL") or os.getenv("DEEPSEEK_MODEL", "deepseek-chat")
    return ApiConfig(api_key.strip(), base_url.strip().rstrip("/"), model.strip(), str(path))


def diagnostics(config: ApiConfig, *, network_mode: str = "default") -> str:
    mode = "packaged" if is_frozen() else "source"
    return (
        f"DIAG runtime={mode} api_key={'configured' if config.key_configured else 'missing'} "
        f"config_source={config.source} model={config.model} base_url={config.base_url} "
        f"network={network_mode}"
    )
