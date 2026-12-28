"""Set up the NVIDIA files that let Windows PCs transcribe on the graphics card.

Nothing is downloaded until the user clicks. The files are NVIDIA's own packages
from PyPI, pinned by SHA-256, and are kept in one folder that Remove deletes.
Then a separate process transcribes on the card, because a bad driver can end the
whole program. The card is only used once that has worked.
"""
from __future__ import annotations

import hashlib
import logging
import shutil
import subprocess
import sys
import tempfile
import threading
import zipfile
from pathlib import Path
from typing import Callable, NamedTuple, Optional, Sequence

import httpx

from app import cuda

STALL_SECONDS = 60.0
CHECK_SECONDS = 600.0
SPACE_NEEDED = 3_000_000_000  # the unpacked files, plus the largest package while unpacking
OLDEST_DRIVER = 12000  # CUDA 12.0
COMPLETE = "complete"  # this file is in the folder once everything is unpacked


class Package(NamedTuple):
    name: str
    size: int
    sha256: str
    url: str


_PYPI = "https://files.pythonhosted.org/packages/"
# cuDNN has to be the version whose cudnn64_9.dll comes with ctranslate2.
PACKAGES = (
    Package("cublas", 553153899, "1e5fee10662e6e52bd71dec533fbbd4971bb70a5f24f3bc3793e5c2e9dc640bf",
            _PYPI + "45/a1/a17fade6567c57452cfc8f967a40d1035bb9301db52f27808167fbb2be2f/"
                    "nvidia_cublas_cu12-12.9.1.4-py3-none-win_amd64.whl"),
    Package("cudnn", 692992268, "c6288de7d63e6cf62988f0923f96dc339cea362decb1bf5b3141883392a7d65e",
            _PYPI + "3d/90/0bd6e586701b3a890fd38aa71c387dab4883d619d6e5ad912ccbd05bfd67/"
                    "nvidia_cudnn_cu12-9.10.2.21-py3-none-win_amd64.whl"),
    Package("nvrtc", 76408187, "72972ebdcf504d69462d3bcd67e7b81edd25d0fb85a2c46d3ea3517666636349",
            _PYPI + "52/de/823919be3b9d0ccbf1f784035423c5f18f4267fb0123558d58b813c6ec86/"
                    "nvidia_cuda_nvrtc_cu12-12.9.86-py3-none-win_amd64.whl"),
)
_UNUSED = ("nvblas64_12.dll", "nvrtc64_120_0.alt.dll")


class SetupError(Exception):
    """A failure whose message is shown to the user."""


class _Cancelled(Exception):
    pass


def check_command(result: Path) -> list[str]:
    run = [] if getattr(sys, "frozen", False) else [str(Path(__file__).with_name("run.py"))]
    return [sys.executable, *run, "--gpu-check", str(result)]


def check_card(folder: Path) -> None:
    """Runs in the separate process: transcribe a second of noise on the card."""
    import numpy as np
    from faster_whisper import WhisperModel

    if not cuda.load(folder):
        raise RuntimeError("The NVIDIA files couldn't be loaded")
    noise = np.random.default_rng(0).normal(0, 0.05, 16000).astype(np.float32)
    model = WhisperModel("tiny", device="cuda", compute_type="int8")
    segments, _ = model.transcribe(noise, language="en", vad_filter=False)
    list(segments)


class CudaSetup:
    def __init__(
        self,
        folder: Optional[Path],
        *,
        card: Callable[[], Optional[dict]] = cuda.graphics_card,
        packages: Sequence[Package] = PACKAGES,
        command: Callable[[Path], list[str]] = check_command,
        transport: Optional[httpx.BaseTransport] = None,
    ) -> None:
        self._folder = folder
        self._find_card = card
        self._card: Optional[dict] = None
        self._packages = packages
        self._command = command
        self._transport = transport
        self._total = sum(p.size for p in packages)
        self._cancel = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._busy: Optional[dict] = None  # what is happening now
        self._error = ""

    # --- what the settings show --------------------------------------------
    def _has(self, name: str) -> bool:
        return bool(self._folder and (self._folder / name).is_file())

    def state(self) -> dict:
        busy = self._busy
        if busy:
            return {"button": "Cancel", "action": "cancel", "remove": False, **busy}
        self._card = self._card or (self._find_card() if self._folder else None)
        base = {"status": "none", "text": "No NVIDIA graphics card was found, so speech is transcribed on the processor.",
                "button": "", "action": "", "remove": bool(self._folder and self._folder.exists())}
        if not self._card:
            return base
        name = f"{self._card['name']} ({self._card['memory'] / 2**30:.0f} GB)"
        if self._error:
            base.update(status="error", text=self._error, button="Try Again", action="run")
        elif self._has(cuda.READY):
            base.update(status="ready", text=f"{name} is set up and is used to transcribe speech.")
        elif self._card["cuda"] < OLDEST_DRIVER:
            base.update(status="driver", text=f"The driver of your {name} is too old. Update it from nvidia.com, "
                                              "then open NexaDub again.")
        else:
            base.update(
                status="missing", button="Set Up", action="run",
                text=f"{name} can make transcription faster. NexaDub needs NVIDIA's CUDA files for that: a "
                     f"{self._total / 1e9:.1f} GB download that takes 2 GB of space. They come from NVIDIA's "
                     "packages on PyPI, under NVIDIA's license.")
        return base

    def cancel(self) -> None:
        self._cancel.set()

    def start(self) -> dict:
        with self._lock:
            if self._folder and (self._thread is None or not self._thread.is_alive()):
                self._cancel.clear()
                self._error = ""
                self._busy = {"status": "working", "text": "Starting…"}
                self._thread = threading.Thread(target=self.run, daemon=True)
                self._thread.start()
        return self.state()

    def remove(self) -> dict:
        with self._lock:
            if self._folder and not self._busy:
                self._error = ""
                try:
                    # Without this file a new start doesn't load the others.
                    (self._folder / cuda.READY).unlink(missing_ok=True)
                    (self._folder / COMPLETE).unlink(missing_ok=True)
                    if self._folder.exists():
                        shutil.rmtree(self._folder)
                except OSError:
                    self._error = "The files are in use. Close NexaDub, open it again, then remove them."
        return self.state()

    def run(self) -> dict:
        try:
            self._run()
        except _Cancelled:
            pass
        except SetupError as exc:
            self._error = str(exc)
        except httpx.HTTPError:
            self._error = "The download stopped. Check your internet connection and try again: it carries on where it was."
        except Exception as exc:  # noqa: BLE001
            logging.exception("NVIDIA setup failed")
            self._error = f"The setup didn't work: {exc}"
        finally:
            self._busy = None
        return self.state()

    # --- the work ----------------------------------------------------------
    def _check_cancelled(self) -> None:
        if self._cancel.is_set():
            raise _Cancelled

    def _run(self) -> None:
        folder = self._folder
        assert folder
        if not self._has(COMPLETE):
            folder.mkdir(parents=True, exist_ok=True)
            have = sum(f.stat().st_size for f in folder.iterdir() if f.is_file())
            if shutil.disk_usage(folder).free + have < SPACE_NEEDED:
                raise SetupError("There isn't enough free space on this drive: the setup needs 3 GB.")
            done = 0
            with httpx.Client(follow_redirects=True, timeout=STALL_SECONDS, transport=self._transport) as client:
                for package in self._packages:
                    unpacked = folder / f"{package.name}.done"
                    if not unpacked.is_file():
                        archive = self._download(client, package, done)
                        self._unpack(archive, package)
                        unpacked.touch()
                        archive.unlink()
                    done += package.size
            (folder / COMPLETE).touch()
        self._test()
        (folder / cuda.READY).touch()

    def _download(self, client: httpx.Client, package: Package, before: int) -> Path:
        """Download a package, carrying on where an earlier try stopped."""
        assert self._folder
        path = self._folder / f"{package.name}.whl"
        digest = hashlib.sha256()
        received = 0
        if path.exists():
            with open(path, "rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    digest.update(chunk)
                    received += len(chunk)

        def show() -> None:
            self._busy = {"status": "working", "received": before + received, "total": self._total,
                          "text": f"Downloading NVIDIA's files: {(before + received) / 1e6:.0f} of "
                                  f"{self._total / 1e6:.0f} MB. You can keep using NexaDub."}

        show()
        if received < package.size:
            headers = {"Range": f"bytes={received}-"} if received else {}
            with client.stream("GET", package.url, headers=headers) as res:
                if res.status_code not in (200, 206):
                    raise SetupError(f"The download failed (error {res.status_code}). Try again later.")
                if res.status_code == 200 and received:  # the server started over
                    digest, received = hashlib.sha256(), 0
                with open(path, "ab" if received else "wb") as out:
                    for chunk in res.iter_bytes(1 << 20):
                        self._check_cancelled()
                        out.write(chunk)
                        digest.update(chunk)
                        received += len(chunk)
                        show()
        if digest.hexdigest() != package.sha256:
            path.unlink()
            raise SetupError("The download was damaged, so it was deleted. Try again.")
        return path

    def _unpack(self, archive: Path, package: Package) -> None:
        assert self._folder
        self._busy = {"status": "working", "text": "Unpacking NVIDIA's files…"}
        with zipfile.ZipFile(archive) as z:
            for item in z.infolist():
                name = item.filename.rsplit("/", 1)[-1]
                if name == "License.txt":
                    name = f"{package.name}-license.txt"
                elif not name.endswith(".dll") or name in _UNUSED:
                    continue
                with z.open(item) as src, open(self._folder / name, "wb") as out:
                    while chunk := src.read(1 << 20):
                        self._check_cancelled()
                        out.write(chunk)

    def _test(self) -> None:
        self._busy = {"status": "working", "text": "Testing the graphics card…"}
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            result = Path(tmp) / "result.txt"
            process = subprocess.Popen(self._command(result), stdin=subprocess.DEVNULL,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            waited = 0.0
            try:
                while process.poll() is None:
                    self._check_cancelled()
                    if waited > CHECK_SECONDS:
                        raise SetupError("The test of the graphics card took too long. Speech is still "
                                         "transcribed on the processor.")
                    self._cancel.wait(0.25)
                    waited += 0.25
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
            text = result.read_text(encoding="utf-8").strip() if result.exists() else ""
        if process.returncode != 0 or text != "ok":
            reason = text or f"the test stopped unexpectedly, code {process.returncode}"
            raise SetupError(f"The graphics card didn't pass its test ({reason}). Speech is still transcribed "
                             "on the processor. Updating the NVIDIA driver can help.")
