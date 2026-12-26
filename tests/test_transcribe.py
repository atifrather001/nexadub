import sys
import tempfile
import types
import unittest
import wave
from pathlib import Path
from unittest import mock

import numpy  # noqa: F401 - loaded before sys.modules is patched, it can't load twice

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import transcribe

MISSING = "Library cublas64_12.dll is not found or cannot be loaded"


class FakeModel:
    """Loads on any device, then fails on the graphics card while transcribing."""

    devices: list = []
    broken = ("auto", "cuda")

    def __init__(self, size, device, compute_type):
        self.device = device
        FakeModel.devices.append(device)

    def transcribe(self, audio, **kwargs):
        def segments():
            if self.device in self.broken:
                raise RuntimeError(MISSING)
            yield types.SimpleNamespace(start=0.0, end=1.0, text=" hello ")

        return segments(), types.SimpleNamespace(duration=1.0, language="en")


class DeviceTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.wav = Path(tmp.name) / "a.wav"
        with wave.open(str(self.wav), "wb") as fh:
            fh.setparams((1, 2, 16000, 0, "NONE", ""))
            fh.writeframes(bytes(32000))
        FakeModel.devices = []
        self.notes = []
        patch = mock.patch.dict(sys.modules, faster_whisper=types.SimpleNamespace(WhisperModel=FakeModel))
        patch.start()
        self.addCleanup(patch.stop)

    def run_auto(self, device="auto"):
        return transcribe.transcribe(self.wav, "tiny", device, "int8", "", note=self.notes.append)

    def test_failure_on_the_graphics_card_falls_back_to_cpu(self):
        with mock.patch.object(transcribe, "_usable_device", lambda d: d), self.assertLogs(level="ERROR"):
            segments, _ = self.run_auto()
        self.assertEqual((segments[0]["text"], FakeModel.devices), ("hello", ["auto", "cpu"]))
        self.assertIn(MISSING, self.notes[0])

    def test_windows_without_nvidia_libraries_goes_straight_to_cpu(self):
        with mock.patch.object(transcribe.sys, "platform", "win32"), \
                mock.patch.object(transcribe.ctypes, "WinDLL", side_effect=OSError(MISSING), create=True):
            self.run_auto()
        self.assertEqual(FakeModel.devices, ["cpu"])
        self.assertIn("on the processor", self.notes[0])

    def test_windows_with_nvidia_libraries_uses_the_card(self):
        with mock.patch.object(transcribe.sys, "platform", "win32"), \
                mock.patch.object(transcribe.ctypes, "WinDLL", create=True), \
                mock.patch.object(FakeModel, "broken", ()):
            self.run_auto()
        self.assertEqual(FakeModel.devices, ["auto"])

    def test_cpu_errors_are_reported(self):
        with mock.patch.object(FakeModel, "broken", ("cpu",)), self.assertRaisesRegex(RuntimeError, "cublas"):
            self.run_auto("cpu")


if __name__ == "__main__":
    unittest.main()
