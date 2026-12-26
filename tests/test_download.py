import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import yt_dlp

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
        self.assertIn("didn't accept your Firefox sign-in", str(e))

    def test_browser_that_is_not_installed(self):
        e = self.fail_with(FileNotFoundError("could not find firefox cookies database in x"), cookies_browser="firefox")
        self.assertIn("couldn't read", str(e))
        self.assertEqual(e.code, "youtube_signin")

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
