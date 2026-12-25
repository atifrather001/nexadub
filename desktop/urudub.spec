# -*- mode: python ; coding: utf-8 -*-

from PyInstaller.utils.hooks import collect_data_files
import os

block_cipher = None

# Project root is where pyinstaller is run from (urdu-dub/)
PROJECT_ROOT = os.path.abspath(".")

# Collect the FastAPI static files
static_dir = os.path.join(PROJECT_ROOT, "app", "static")
fonts_dir = os.path.join(PROJECT_ROOT, "app", "fonts")
assets_dir = os.path.abspath("desktop/assets")

# Add all MLX native libraries (libmlx.dylib, libjaccl.dylib, mlx.metallib).
# PyInstaller's dependency scan misses libjaccl.dylib and the metallib.
try:
    import importlib.util

    _spec = importlib.util.find_spec("mlx")
    _mlx_dirs = list(_spec.submodule_search_locations or []) if _spec else []
    _mlx_lib = os.path.join(_mlx_dirs[0], "lib") if _mlx_dirs else ""
    _mlx_binaries = (
        [
            (os.path.join(_mlx_lib, name), "mlx/lib")
            for name in os.listdir(_mlx_lib)
            if name.endswith((".dylib", ".metallib"))
        ]
        if _mlx_lib and os.path.isdir(_mlx_lib)
        else []
    )
except Exception:
    _mlx_binaries = []

# MLX imports some submodules dynamically (e.g. mlx._reprlib_fix), which
# PyInstaller's static analysis misses. Collect all mlx + mlx_whisper modules.
try:
    from PyInstaller.utils.hooks import collect_submodules as _collect_submodules

    _mlx_hidden = _collect_submodules("mlx") + _collect_submodules("mlx_whisper")
except Exception:
    _mlx_hidden = []

# mlx_whisper also needs its asset data files (mel_filters.npz, tiktoken vocab)
try:
    from PyInstaller.utils.hooks import collect_data_files as _collect_data_files

    _mlx_data = _collect_data_files("mlx_whisper")
except Exception:
    _mlx_data = []

a = Analysis(
    ["run.py"],
    pathex=[PROJECT_ROOT],
    binaries=_mlx_binaries,
    datas=[
        (static_dir, "app/static"),
        (fonts_dir, "app/fonts"),
        (assets_dir, "app/static/assets"),
    ] + _mlx_data,
    hiddenimports=[
        "fastapi",
        "uvicorn",
        "starlette",
        "yt_dlp",
        "faster_whisper",
        "edge_tts",
        "webview",
        "desktop.app",
        "desktop.api",
        "desktop.models",
        "desktop.fileio",
        "desktop.config",
        "mlx_whisper",
        "mlx",
    ] + _mlx_hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="NexaDub",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
)

app = BUNDLE(
    exe,
    name="NexaDub.app",
    icon=None,
    bundle_identifier="com.nexadub.app",
    info_plist={
        "CFBundleName": "NexaDub",
        "CFBundleDisplayName": "NexaDub",
        "CFBundleIdentifier": "com.nexadub.app",
        "CFBundleVersion": "2.0.0",
        "CFBundleShortVersionString": "2.0.0",
        "NSHighResolutionCapable": "True",
        "NSRequiresAquaSystemAppearance": "False",
    },
)
