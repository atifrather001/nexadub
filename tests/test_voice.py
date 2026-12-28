import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.tts import spoken


class SpokenTest(unittest.TestCase):
    def test_names_are_spelled_for_the_voice(self):
        for text, expected in {
            "علی ابن ابی طالب نے کہا۔": "علی ابن أبی طالب نے کہا۔",
            "سعد بن ابی وقاص": "سعد بن أبی وقاص",
            "ابی بن کعب": "ابی بن کعب",
            "غزوۂ احد میں": "غزوہ اوحد میں",
            "اللہ احد ہے، واحد ہے": "اللہ احد ہے، واحد ہے",
            "سورہ آلِ عمران": "سورہ آلے عمران",
            "سورہ آل عمران": "سورہ آلے عمران",
            "عمرو بن العاص اور عمر": "امرو بن العاص اور عمر",
        }.items():
            self.assertEqual(spoken(text), expected)

    def test_vowel_marks_are_dropped_except_the_linking_zer(self):
        self.assertEqual(spoken("سُنّت اور نبیِ کریم"), "سنت اور نبی کریم")
        self.assertEqual(spoken("اہلِ بیت، فوراً، اعلیٰ"), "اہلِ بیت، فوراً، اعلیٰ")
        self.assertEqual(spoken("اِس کتاب"), "اس کتاب")


if __name__ == "__main__":
    unittest.main()
