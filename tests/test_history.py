import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.history import History


class HistoryTest(unittest.TestCase):
    def test_clearing_keeps_the_log_and_the_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            video = Path(tmp) / "a.mp4"
            video.write_bytes(b"1234")
            history = History(Path(tmp) / "history.json")
            history.record("a" * 12, "First", "https://example.com", video)
            history.clear()
            self.assertTrue(video.exists())
            history.record("b" * 12, "ویڈیو", "x.mp4", Path(tmp) / "gone.mp4")
            self.assertEqual([(r["title"], r["cleared"], r["available"]) for r in history.rows()],
                             [("ویڈیو", False, False), ("First", True, True)])
            self.assertEqual(history.rows()[1]["source"], "https://example.com")


if __name__ == "__main__":
    unittest.main()
