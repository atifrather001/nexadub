import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import yt_dlp
from yt_dlp import cookies

from app import download

BOT = ("ERROR: [youtube] C5DzwA4-GvI: Sign in to confirm you’re not a bot. This helps protect our community. "
       "Use --cookies-from-browser or --cookies for the authentication.")


class DownloadErrorTest(unittest.TestCase):
    def fail_with(self, error, **cookies):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(yt_dlp.YoutubeDL, "__init__", side_effect=error), \
                self.assertRaises(download.DownloadError) as caught:
            download.download_video("https://youtu.be/x", Path(tmp), 720, 0, **cookies)
        return caught.exception

    def test_bot_check_offers_sign_in_in_plain_words(self):
        e = self.fail_with(yt_dlp.utils.DownloadError(BOT))
        self.assertEqual(e.code, "youtube_signin")
        self.assertNotIn("--cookies", str(e))

    def test_sign_in_that_did_not_work(self):
        e = self.fail_with(yt_dlp.utils.DownloadError(BOT), cookies_browser="firefox")
        self.assertIn("didn't accept the sign-in from your Firefox", str(e))

    def with_firefox(self, make_profile):
        """Run the real yt-dlp against a made-up Firefox folder. No network."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Profiles"
            make_profile(root)
            with mock.patch.object(cookies, "_firefox_browser_dirs", lambda: iter([str(root)])), \
                    mock.patch.object(yt_dlp.YoutubeDL, "extract_info", side_effect=yt_dlp.utils.DownloadError(BOT)), \
                    self.assertRaises(download.DownloadError) as caught:
                found = download.browser_found("firefox")
                download.download_video("https://youtu.be/x", Path(tmp) / "o", 720, 0, cookies_browser="firefox")
        self.assertEqual(caught.exception.code, "youtube_signin")
        return found, str(caught.exception), caught.exception.detail

    def profile(self, *names):
        def make(root):
            folder = root / "a.default-release"
            folder.mkdir(parents=True)
            db = sqlite3.connect(folder / "cookies.sqlite")
            db.execute("create table moz_cookies(host, name, value, path, expiry, isSecure, originAttributes)")
            for name in names:
                db.execute("insert into moz_cookies values('.youtube.com', ?, 'x', '/', 99999999999, 1, '')", (name,))
            db.commit()
            db.close()
        return make

    def test_firefox_missing(self):
        found, message, detail = self.with_firefox(lambda root: None)
        self.assertFalse(found)
        self.assertIn("can't find Firefox", message)
        self.assertIn("could not find firefox cookies", detail)

    def test_firefox_not_signed_in(self):
        found, message, _ = self.with_firefox(self.profile("PREF"))
        self.assertTrue(found)
        self.assertIn("isn't signed in", message)

    def test_firefox_signed_in_but_refused(self):
        self.assertIn("didn't accept", self.with_firefox(self.profile("SAPISID"))[1])

    def test_firefox_damaged_or_locked(self):
        def damaged(root):
            (root / "a").mkdir(parents=True)
            (root / "a" / "cookies.sqlite").write_text("not a database" * 100)

        _, message, detail = self.with_firefox(damaged)
        self.assertIn("couldn't read", message)
        self.assertIn("not a database", detail)
        with mock.patch.object(cookies.shutil, "copy", side_effect=PermissionError(13, "Permission denied", "x")):
            self.assertIn("Close Firefox", self.with_firefox(self.profile())[1])

    def test_video_that_needs_an_account(self):
        age = yt_dlp.utils.DownloadError(
            "ERROR: [youtube] abc: Sign in to confirm your age. This video may be inappropriate for some users. "
            "Use --cookies-from-browser or --cookies for the authentication. See  https://github.com/x")
        for chosen in ({}, {"cookies_browser": "firefox"}):
            message = str(self.fail_with(age, **chosen))
            self.assertIn("The site says: Sign in to confirm your age. This video may be inappropriate for some users.",
                          message)
            self.assertNotIn("--cookies", message)

    def test_cookies_file(self):
        self.assertIn("isn't there", str(self.fail_with(None, cookies_file="/no/such/file")))
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "cookies.txt"
            bad.write_text("hello")
            with self.assertRaises(download.DownloadError) as caught:  # the real yt-dlp, no network
                download.download_video("https://127.0.0.1:1/x", Path(tmp), 720, 0, cookies_file=str(bad))
        self.assertIn("Netscape", str(caught.exception))

    def test_other_errors_keep_their_text(self):
        e = self.fail_with(yt_dlp.utils.DownloadError("ERROR: [youtube] x: Private video"))
        self.assertEqual((e.code, str(e)), ("", "The video couldn't be downloaded. [youtube] x: Private video"))


if __name__ == "__main__":
    unittest.main()
