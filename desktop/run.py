"""Desktop entry point for NexaDub.

Launches the FastAPI server on a local port and opens a native pywebview window
pointing at it. Bundled with PyInstaller (desktop/nexadub.spec).

``--smoke-test [speech.wav]`` checks that everything the app needs is in the
bundle, without opening a window. The build scripts run it on every installer.
"""
from __future__ import annotations

import multiprocessing
import os
import sys
from pathlib import Path

# Ensure the project root is on sys.path so `desktop` and `app` packages can be
# imported regardless of how this script is launched.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import socket
import subprocess
import threading
import time as _time
import urllib.request

# Page settings live in localStorage, which belongs to one address, so the port
# has to stay the same between launches.
PREFERRED_PORT = 47615


def prepare_environment() -> None:
    """Set up what a windowed app lacks. Runs before the app modules load."""
    # A windowed app has no console, and libraries that print would crash.
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))

    path = os.environ.get("PATH", "").split(os.pathsep)
    exe = ".exe" if sys.platform == "win32" else ""
    if getattr(sys, "frozen", False):
        bundled = Path(sys._MEIPASS) / "bin"  # type: ignore[attr-defined]
    else:
        bundled = Path(__file__).resolve().parent.parent / "vendor" / sys.platform
    if (bundled / f"ffmpeg{exe}").exists():
        path.insert(0, str(bundled))
        os.environ.setdefault("FFMPEG_PATH", str(bundled / f"ffmpeg{exe}"))
        os.environ.setdefault("FFPROBE_PATH", str(bundled / f"ffprobe{exe}"))
    if (bundled / f"deno{exe}").exists():
        os.environ["NEXADUB_DENO"] = str(bundled / f"deno{exe}")
    if sys.platform == "darwin":
        # Apps opened from Finder don't see Homebrew (yt-dlp can use its deno).
        path += [p for p in ("/opt/homebrew/bin", "/usr/local/bin") if p not in path]
    os.environ["PATH"] = os.pathsep.join(path)

    if sys.platform == "win32" and os.environ.get("LOCALAPPDATA"):
        # Local, not roaming: the NVIDIA files take 2 GB.
        os.environ.setdefault("NEXADUB_CUDA", str(Path(os.environ["LOCALAPPDATA"]) / "NexaDub" / "cuda"))

    if sys.platform == "win32":
        # Without this every ffmpeg call flashes a black console window.
        original = subprocess.Popen.__init__

        def quiet(self, *args, **kwargs):
            kwargs["creationflags"] = kwargs.get("creationflags", 0) | subprocess.CREATE_NO_WINDOW
            original(self, *args, **kwargs)

        subprocess.Popen.__init__ = quiet  # type: ignore[method-assign]


def find_free_port() -> int:
    """Return the usual port, or any free one when it is taken."""
    for port in (PREFERRED_PORT, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if sys.platform != "win32":
                # Reopening right after quitting must get the same port again.
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("127.0.0.1", port))
                return s.getsockname()[1]
            except OSError:
                continue
    raise RuntimeError("No free local port")


def start_server(port: int) -> str:
    """Run the FastAPI app in the background and return its address."""
    import uvicorn

    from desktop.app import app as fastapi_app

    threading.Thread(
        target=lambda: uvicorn.run(fastapi_app, host="127.0.0.1", port=port, log_level="warning"),
        daemon=True,
    ).start()
    base_url = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            urllib.request.urlopen(f"{base_url}/healthz", timeout=1.0)
            break
        except Exception:
            _time.sleep(0.1)
    return base_url


def smoke_test(speech: str | None) -> None:
    import numpy as np
    from faster_whisper.vad import get_speech_timestamps

    import edge_tts  # noqa: F401
    import gtts  # noqa: F401
    import webview  # noqa: F401
    import yt_dlp  # noqa: F401
    from desktop.config import DesktopConfig

    # The file missing from 2.0.4 on Windows: fails unless silero_vad_v6.onnx is bundled.
    get_speech_timestamps(np.zeros(16000, dtype=np.float32))

    cfg = DesktopConfig()
    for tool in (cfg.ffmpeg, cfg.ffprobe):
        if getattr(sys, "frozen", False) and not Path(tool).is_relative_to(sys._MEIPASS):  # type: ignore[attr-defined]
            raise RuntimeError(f"{tool} is not the bundled one")
        subprocess.run([tool, "-version"], check=True, capture_output=True)

    # YouTube downloads with a sign-in need deno and the scripts it runs.
    from yt_dlp.utils._jsruntime import DenoJsRuntime
    from yt_dlp_ejs.yt import solver

    deno = DenoJsRuntime(os.environ.get("NEXADUB_DENO")).info
    if deno is None or not deno.supported or not solver.core() or not solver.lib():
        raise RuntimeError(f"YouTube helper missing: {deno}")
    if getattr(sys, "frozen", False) and not Path(deno.path).is_relative_to(sys._MEIPASS):  # type: ignore[attr-defined]
        raise RuntimeError(f"{deno.path} is not the bundled one")
    subprocess.run([deno.path, "eval", "if ([1, 2].map((x) => x * 2)[1] !== 4) Deno.exit(1)"], check=True)

    from desktop import keystore

    os.environ["NEXADUB_KEY_SERVICE"] = "NexaDub smoke test"
    for name in ("openai", "claude"):
        if (keystore.save(name, name), keystore.load(name), keystore.delete(name), keystore.load(name)) != (
                "", (name, ""), "", ("", "")):
            raise RuntimeError("The password store doesn't work")

    # Everything the Claude translation loads, up to the point of sending a request.
    import anthropic

    anthropic.AsyncAnthropic(api_key="dummy").beta.messages.stream(
        model="claude-opus-5-6", max_tokens=1, messages=[{"role": "user", "content": "."}])

    base_url = start_server(find_free_port())
    for page in ("/", "/static/app.js", "/static/assets/logo.png", "/static/licenses.txt", "/api/app/info"):
        urllib.request.urlopen(base_url + page, timeout=10).read()

    if sys.platform == "darwin":
        import mlx.core as mx
        import mlx_whisper  # noqa: F401

        mx.eval(mx.ones(4) * 2)

    if os.environ.get("NEXADUB_SMOKE_CUDA"):
        smoke_test_cuda()

    if speech:
        import tempfile

        from app.media import extract_audio
        from desktop.models import transcribe_faster_whisper, transcribe_mlx

        with tempfile.TemporaryDirectory() as tmp:
            wav = extract_audio(cfg.ffmpeg, Path(speech), Path(tmp) / "audio.wav")
            # "cuda" stands in for a PC with an NVIDIA card but no CUDA libraries:
            # it has to end up on the CPU instead of failing.
            runs = [transcribe_faster_whisper(wav, "tiny", d, "int8", None) for d in ("auto", "cuda")]
            if sys.platform == "darwin":
                runs.append(transcribe_mlx(wav, "tiny", None))
        for segments, _ in runs:
            text = " ".join(s["text"] for s in segments)
            print("Heard:", text)
            if "video" not in text.lower():
                raise RuntimeError(f"Unexpected transcript: {text!r}")


def smoke_test_cuda() -> None:
    """Fetch the NVIDIA files for real and load them. The build machine has no
    NVIDIA card, so the last step, transcribing on one, has to fail cleanly."""
    import tempfile

    from desktop.cuda_setup import COMPLETE, CudaSetup

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        folder = Path(tmp) / "cuda"
        os.environ["NEXADUB_CUDA"] = str(folder)
        setup = CudaSetup(folder, card=lambda: {"name": "Test card", "memory": 8 << 30, "cuda": 12090})
        state = setup.run()
        print("NVIDIA setup:", state["text"])
        if (not (folder / COMPLETE).is_file() or "didn't pass its test" not in state["text"]
                or "couldn't be loaded" in state["text"] or "unexpectedly" in state["text"]):
            raise RuntimeError("The NVIDIA files don't work")
        if setup.remove()["remove"]:
            raise RuntimeError("The NVIDIA files weren't removed")


def main() -> None:
    multiprocessing.freeze_support()
    prepare_environment()

    if "--smoke-test" in sys.argv:
        log = os.environ.get("NEXADUB_SMOKE_LOG")
        if log:
            sys.stdout = sys.stderr = open(log, "w", encoding="utf-8", buffering=1)
        args = sys.argv[sys.argv.index("--smoke-test") + 1:]
        try:
            smoke_test(args[0] if args else None)
            print("Smoke test passed")
        except BaseException:
            import traceback

            traceback.print_exc()
            os._exit(1)
        os._exit(0)

    if "--gpu-check" in sys.argv:
        # Started by desktop/cuda_setup.py, which reads the answer from this file.
        result = Path(sys.argv[sys.argv.index("--gpu-check") + 1])
        try:
            from app import cuda
            from desktop.cuda_setup import check_card

            check_card(cuda.folder())
            result.write_text("ok", encoding="utf-8")
        except BaseException as exc:
            result.write_text(f"{type(exc).__name__}: {exc}", encoding="utf-8")
            os._exit(1)
        os._exit(0)

    import webview

    from desktop.api import DesktopAPI
    from desktop.config import DesktopConfig
    from desktop.version import APP_NAME

    base_url = start_server(find_free_port())
    webview.create_window(
        title=f"{APP_NAME} — Dub any video into Urdu",
        url=base_url,
        width=1200,
        height=800,
        min_size=(900, 700),
        resizable=True,
        js_api=DesktopAPI(),
    )
    # Not private: the page keeps its settings in localStorage.
    webview.start(debug=False, private_mode=False, storage_path=str(DesktopConfig().app_dir / "webview"))
    # Without this a dub in progress keeps the closed app running unseen, and an
    # update can't replace its files.
    os._exit(0)


if __name__ == "__main__":
    main()
