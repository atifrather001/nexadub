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
            "نکاحِ متعہ کی": "نکاح موتا کی",
            "السلام علیکم ورحمۃ اللہ": "السلامو علیکم ورحمۃ اللہ",
            "وعلیکم السلام": "وعلیکم سلام",
            "ابراہیم علیہ السلام نے": "ابراہیم علیہ سلام نے",
            "نبی صلی اللہ علیہ وسلم": "نبی صلاللاہو علیہ وسلم",
            "اہلِ سنت و جماعت": "اہلِ صنت و جماعت",
            "عمر بن خطاب کا خطاب": "عمر بن خط طاب کا خطاب",
            "اُس نے اُسے اس سے": "اوس نے اوسے اس سے",
        }.items():
            self.assertEqual(spoken(text), expected)

    def test_vowel_marks_are_dropped_where_the_voice_stumbles(self):
        self.assertEqual(spoken("مُحَمَّد اور نبیِ کریم"), "محمد اور نبی کریم")
        self.assertEqual(spoken("قرآنِ کریم، علمِ غیب"), "قرآن کریم، علم غیب")
        self.assertEqual(spoken("اہلِ بیت، براہِ راست، فوراً، اعلیٰ"), "اہلِ بیت، براہِ راست، فوراً، اعلیٰ")
        self.assertEqual(spoken("اِس کتاب"), "اس کتاب")


if __name__ == "__main__":
    unittest.main()
