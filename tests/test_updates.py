import hashlib
import sys
import tempfile
import unittest
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from desktop.updates import Updater, is_newer
from desktop.version import REPO_URL, installer_name

BODY = b"installer" * 1000


class UpdaterTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.opened = []

    def updater(self, tag="v9.0.0", body=BODY, digest=None, name=None, url=None, status=200):
        name = name or installer_name("9.0.0", "win32")
        release = {"tag_name": tag, "assets": [{
            "name": name, "size": len(BODY), "state": "uploaded",
            "digest": digest or "sha256:" + hashlib.sha256(BODY).hexdigest(),
            "browser_download_url": url or f"{REPO_URL}/releases/download/{tag}/{name}",
        }]}

        def handle(request):
            if request.url.host == "api.github.com":
                return httpx.Response(status, json=release)
            return httpx.Response(200, content=body)

        return Updater(
            app_name="NexaDub", version="2.1.0", repo_url=REPO_URL, platform="win32",
            installer_name=installer_name, open_path=self.opened.append,
            downloads_dir=self.dir, transport=httpx.MockTransport(handle))

    def test_versions(self):
        self.assertTrue(is_newer("v2.10.0", "2.9.9"))
        self.assertFalse(is_newer("2.1.0", "2.1.0"))
        self.assertFalse(is_newer("nightly", "2.1.0"))

    def test_up_to_date(self):
        self.assertEqual(self.updater(tag="v2.1.0").run()["status"], "current")

    def test_downloads_verifies_and_opens(self):
        u = self.updater()
        self.assertEqual(u.run()["action"], "quit")
        self.assertEqual(self.opened[0].read_bytes(), BODY)
        u.run()  # the same file is used again, not downloaded twice
        self.assertEqual(len(list(self.dir.iterdir())), 1)

    def test_damaged_download_is_deleted(self):
        state = self.updater(body=b"broken").run()
        self.assertIn("damaged", state["text"])
        self.assertEqual((list(self.dir.iterdir()), self.opened), ([], []))

    def test_refuses_unverifiable_or_foreign_files(self):
        for bad in ({"digest": "none"}, {"url": "https://example.com/x.exe"}):
            self.assertIn("couldn't be verified", self.updater(**bad).run()["text"])
        self.assertEqual(self.opened, [])

    def test_missing_installer_and_rate_limit(self):
        self.assertIn("isn't available yet", self.updater(name="other.zip").run()["text"])
        self.assertIn("limiting", self.updater(status=403).run()["text"])


if __name__ == "__main__":
    unittest.main()
