import sys
import tempfile
import unittest
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import media, pipeline


def write(path, *parts):
    """Parts are (seconds, loudness)."""
    data = np.concatenate([np.full((int(s * 44100), 2), v, np.int16) for s, v in parts])
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(44100)
        wf.writeframes(data.tobytes())


class TimelineTest(unittest.TestCase):
    def test_silence_around_a_clip_is_cut(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.wav"
            write(path, (0.2, 0), (1, 5000), (0.8, 0))
            media.trim_silence(path)
            self.assertAlmostEqual(media.wav_duration(path), 1.13, places=2)
            write(path, (1, 0))
            media.trim_silence(path)
            self.assertAlmostEqual(media.wav_duration(path), 1, places=2)

    def test_clips_never_overlap_and_catch_up(self):
        starts = [0, 2, 4, 6, 20]
        durations = [2, 4, 3, 3, 1]
        plan = media._plan(starts, durations, 30)
        for (at, speed), start, dur, nxt in zip(plan, starts, durations, plan[1:] + [(30, 1)]):
            self.assertGreaterEqual(at, start)
            self.assertLessEqual(speed, 1.5)
            self.assertLessEqual(at + dur / speed, nxt[0] + 1e-9)
        self.assertEqual(plan[0], (0, 1))
        self.assertGreater(plan[2][0], 4)
        self.assertEqual(plan[4], (20, 1))  # back in time after the pause

    def test_room_for_a_line(self):
        segments = [{"start": 0, "end": 2}, {"start": 2, "end": 3}, {"start": 9, "end": 10}]
        self.assertEqual(pipeline._room(segments), [2, 2, 2])


if __name__ == "__main__":
    unittest.main()
