"""PyInstaller entry point for the POMELO subtitle CLI worker."""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

from app_paths import resource_dir, runtime_dir


def _configure_utf8_stdio() -> None:
    os.environ["PYTHONIOENCODING"] = "utf-8"
    os.environ["PYTHONUTF8"] = "1"
    os.environ["PYTHONUNBUFFERED"] = "1"
    runtime = runtime_dir()
    if runtime.is_dir():
        os.environ["PATH"] = str(runtime) + os.pathsep + os.environ.get("PATH", "")
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace", write_through=True)
    print(
        f"DIAG worker_started runtime={'packaged' if getattr(sys, 'frozen', False) else 'source'} "
        f"executable={sys.executable} cwd={Path.cwd()} "
        f"meipass={getattr(sys, '_MEIPASS', '') or 'none'}"
    )


def _load_cli():
    cli_path = resource_dir() / "youtube-subtitle-tool.py"
    if not cli_path.exists():
        raise FileNotFoundError(f"找不到 Worker 所需的 CLI 文件：{cli_path}")
    spec = importlib.util.spec_from_file_location("pomelo_cli", cli_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"无法加载 CLI 文件：{cli_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main() -> int:
    _configure_utf8_stdio()
    if len(sys.argv) > 1 and sys.argv[1] == "--api-test":
        from openai import OpenAI

        client = OpenAI(
            api_key=os.environ["POMELO_TEST_KEY"],
            base_url=os.environ["POMELO_TEST_BASE_URL"],
            timeout=30,
            max_retries=0,
        )
        client.chat.completions.create(
            model=os.environ["POMELO_TEST_MODEL"],
            messages=[{"role": "user", "content": "Reply with OK"}],
            max_tokens=4,
        )
        print("API_OK")
        return 0
    cli = _load_cli()
    return int(cli.main())


if __name__ == "__main__":
    raise SystemExit(main())
