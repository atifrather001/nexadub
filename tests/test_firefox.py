import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import firefox


class FirefoxTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        env = {"APPDATA": str(self.dir / "Roaming"), "LOCALAPPDATA": str(self.dir / "Local")}
        for patch in (mock.patch.object(firefox.sys, "platform", "win32"), mock.patch.dict(os.environ, env)):
            patch.start()
            self.addCleanup(patch.stop)
        self.home = self.dir / "Roaming" / "Mozilla" / "Firefox"

    def profile(self, folder, when=1000):
        folder.mkdir(parents=True)
        (folder / "cookies.sqlite").touch()
        os.utime(folder / "cookies.sqlite", (when, when))
        return folder

    def test_usual_place_and_newest_wins(self):
        self.profile(self.home / "Profiles" / "old", 1000)
        new = self.profile(self.home / "Profiles" / "new", 2000)
        self.assertEqual(firefox.find(), new)

    def test_profile_on_another_drive(self):
        elsewhere = self.profile(self.dir / "D" / "My Firefox")
        self.home.mkdir(parents=True)
        (self.home / "profiles.ini").write_text(
            f"[Install1]\nDefault=x\n\n[Profile0]\nName=a%b\nIsRelative=0\nPath={elsewhere}\n", encoding="utf-8")
        self.assertEqual(firefox.find(), elsewhere)

    def test_store_beta(self):
        self.assertIsNone(firefox.find())
        p = self.profile(self.dir / "Local/Packages/Mozilla.FirefoxBeta_x/LocalCache/Roaming/Mozilla/Firefox/Profiles/a")
        self.assertEqual(firefox.find(), p)

    def test_chosen_folder(self):
        p = self.profile(self.dir / "chosen")
        self.assertEqual(firefox.find(f'"{p}"'), p)
        self.assertIsNone(firefox.find(str(self.dir / "nothing")))

    def test_log_says_what_is_missing(self):
        self.assertIn("no such folder", firefox.looked())
        (self.home / "Profiles" / "a").mkdir(parents=True)
        (self.home / "profiles.ini").write_text("[Profile0]\nIsRelative=1\nPath=Profiles/a\n")
        self.assertIn("1 profiles", firefox.looked())
        self.assertIn("no cookies.sqlite", firefox.looked())

    def test_copies_what_firefox_has_not_merged_yet(self):
        p, out = self.dir / "p", self.dir / "out"
        p.mkdir()
        out.mkdir()
        live = sqlite3.connect(p / "cookies.sqlite")  # stays open, like a running Firefox
        self.addCleanup(live.close)
        live.execute("pragma journal_mode=wal")
        live.execute("create table moz_cookies(name)")
        live.execute("insert into moz_cookies values('SAPISID')")
        live.commit()
        firefox.copy_cookies(p, out)
        (out / "alone").mkdir()
        (out / "alone" / "c.sqlite").write_bytes((out / "cookies.sqlite").read_bytes())  # as yt-dlp does
        db = sqlite3.connect(out / "alone" / "c.sqlite")
        self.addCleanup(db.close)
        self.assertEqual(db.execute("select name from moz_cookies").fetchall(), [("SAPISID",)])


if __name__ == "__main__":
    unittest.main()
