# Combined onedir build: GUI and Worker share one isolated PyInstaller output.
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules


ROOT = Path(SPECPATH)
ICON_DIR = ROOT / "assets"
EJS_DATAS = collect_data_files("yt_dlp_ejs")
EJS_HIDDEN = collect_submodules("yt_dlp_ejs")
CLI_DATA = [(str(ROOT / "youtube-subtitle-tool.py"), ".")]
GUI_DATA = [
    (str(ICON_DIR / "pomelo_icon.png"), "assets"),
    (str(ICON_DIR / "pomelo.ico"), "assets"),
]


gui_analysis = Analysis(
    [str(ROOT / "gui.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=GUI_DATA,
    hiddenimports=["app_paths", "api_config"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
gui_pyz = PYZ(gui_analysis.pure)
gui_exe = EXE(
    gui_pyz,
    gui_analysis.scripts,
    exclude_binaries=True,
    name="POMELO",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon=str(ICON_DIR / "pomelo.ico"),
)

worker_analysis = Analysis(
    [str(ROOT / "worker.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=CLI_DATA + EJS_DATAS,
    hiddenimports=["app_paths", "api_config", "translator", "asr", "asr_pipeline", "audio_extractor", "audio_segmenter", "media_downloader", "yt_dlp"] + EJS_HIDDEN,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
worker_pyz = PYZ(worker_analysis.pure)
worker_exe = EXE(
    worker_pyz,
    worker_analysis.scripts,
    exclude_binaries=True,
    name="pomelo-worker",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
)

COLLECT(
    gui_exe,
    worker_exe,
    gui_analysis.binaries,
    gui_analysis.datas,
    worker_analysis.binaries,
    worker_analysis.datas,
    gui_analysis.zipfiles,
    worker_analysis.zipfiles,
    name="POMELO-v1.2.0-beta.1-rebuild",
    strip=False,
    upx=False,
)
