# -*- mode: python ; coding: utf-8 -*-
# One spec for macOS (.app) and Windows (folder with NexaDub.exe).
# Run from the project root: pyinstaller --clean --noconfirm desktop/nexadub.spec
import importlib.util
import os
import sys

from deno import find_deno_bin
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = os.path.abspath(".")
MAC = sys.platform == "darwin"
sys.path.insert(0, ROOT)
from desktop.version import APP_NAME, APP_VERSION, COPYRIGHT

icon = os.path.join(ROOT, "desktop", "assets", "icon.icns" if MAC else "icon.ico")
vendor = os.path.join(ROOT, "vendor", sys.platform)

# ffmpeg and ffprobe ship with the app (desktop/fetch_ffmpeg.py downloads them).
binaries = [(os.path.join(vendor, name), "bin") for name in os.listdir(vendor)]
binaries.append((find_deno_bin(), "bin"))
datas = [
    (os.path.join(ROOT, "app", "static"), "app/static"),
    (os.path.join(ROOT, "app", "fonts"), "app/fonts"),
]
# faster-whisper loads its voice detection model (assets/silero_vad_v6.onnx) at
# run time. PyInstaller has no hook for it, so without this line transcription
# fails with "NO_SUCHFILE ... silero_vad_v6.onnx".
datas += collect_data_files("faster_whisper")

hiddenimports = [
    "yt_dlp", "faster_whisper", "edge_tts", "gtts", "webview", "desktop.models", "yt_dlp_ejs.yt.solver",
] + collect_submodules("uvicorn")

if MAC:
    # PyInstaller's scan misses libjaccl.dylib, the metallib, and modules MLX
    # imports dynamically (e.g. mlx._reprlib_fix).
    mlx_lib = os.path.join(list(importlib.util.find_spec("mlx").submodule_search_locations)[0], "lib")
    binaries += [
        (os.path.join(mlx_lib, name), "mlx/lib")
        for name in os.listdir(mlx_lib) if name.endswith((".dylib", ".metallib"))
    ]
    datas += collect_data_files("mlx_whisper")
    hiddenimports += collect_submodules("mlx") + collect_submodules(
        "mlx_whisper", filter=lambda name: "torch" not in name)

a = Analysis(
    ["run.py"],
    pathex=[ROOT],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    # torch is only used by mlx_whisper's model converter, which the app never runs.
    excludes=["torch", "tkinter", "matplotlib", "IPython", "pytest"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name=APP_NAME,
    icon=icon,
    console=False,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name=APP_NAME, upx=False)

if MAC:
    app = BUNDLE(
        coll,
        name=f"{APP_NAME}.app",
        icon=icon,
        bundle_identifier="com.nexadub.app",
        version=APP_VERSION,
        info_plist={
            "CFBundleDisplayName": APP_NAME,
            "CFBundleVersion": APP_VERSION,
            "NSHumanReadableCopyright": COPYRIGHT,
            "LSApplicationCategoryType": "public.app-category.video",
            "NSHighResolutionCapable": True,
        },
    )
