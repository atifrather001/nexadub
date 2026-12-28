import hashlib
import io
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from desktop import cuda_setup
from desktop.cuda_setup import CudaSetup, Package

CARD = {"name": "RTX", "memory": 8 << 30, "cuda": 12080}


def wheel():
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        for name in ("nvidia/x/bin/cublas64_12.dll", "nvidia/x/bin/nvblas64_12.dll", "nvidia/x/__init__.py",
                     "x.dist-info/licenses/License.txt"):
            z.writestr(name, name * 1000)
    return data.getvalue()


BODY = wheel()


class CudaSetupTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name) / "cuda"
        self.ranges = []

    def setup_with(self, check="open(r'{}', 'w').write('ok')", body=BODY, card=CARD):
        def handle(request):
            wanted = request.headers.get("range")
            self.ranges.append(wanted)
            if wanted:
                return httpx.Response(206, content=body[int(wanted[6:-1]):])
            return httpx.Response(200, content=body)

        return CudaSetup(
            self.dir, card=lambda: card, transport=httpx.MockTransport(handle),
            packages=[Package("cublas", len(BODY), hashlib.sha256(BODY).hexdigest(), "https://example.com/a.whl")],
            command=lambda result: [sys.executable, "-c", check.format(result)])

    def test_sets_up_and_removes(self):
        s = self.setup_with()
        self.assertEqual((s.state()["status"], s.state()["remove"]), ("missing", False))
        self.assertEqual(s.run()["status"], "ready")
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()),
                         ["complete", "cublas-license.txt", "cublas.done", "cublas64_12.dll", "ready"])
        self.assertEqual(s.remove()["status"], "missing")
        self.assertFalse(self.dir.exists())

    def test_carries_on_after_an_interruption(self):
        self.dir.mkdir()
        (self.dir / "cublas.whl").write_bytes(BODY[:100])
        self.assertEqual(self.setup_with().run()["status"], "ready")
        self.assertEqual(self.ranges, ["bytes=100-"])

    def test_damaged_download(self):
        state = self.setup_with(body=b"x" * len(BODY)).run()
        self.assertIn("damaged", state["text"])
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_card_that_fails_or_crashes_is_not_used(self):
        for check, reason in (("import sys; open(r'{}', 'w').write('no luck'); sys.exit(1)", "no luck"),
                              ("import os; os._exit(3)", "code 3")):
            state = self.setup_with(check=check).run()
            self.assertEqual((state["status"], state["button"]), ("error", "Try Again"))
            self.assertIn(reason, state["text"])
            self.assertFalse((self.dir / "ready").exists())
        self.assertEqual(self.ranges, [None])  # the second try didn't download again

    def test_full_drive(self):
        with mock.patch.object(cuda_setup.shutil, "disk_usage", return_value=mock.Mock(free=10**9)):
            self.assertIn("free space", self.setup_with().run()["text"])
        self.assertEqual(self.ranges, [])

    def test_cancel_while_testing(self):
        s = self.setup_with(check="import time; time.sleep(60)")
        s.start()
        while "Testing" not in s.state()["text"]:
            pass
        s.cancel()
        s._thread.join(10)
        self.assertEqual(s.state()["status"], "missing")

    def test_no_card_or_old_driver(self):
        self.assertEqual(self.setup_with(card=None).state()["button"], "")
        self.assertEqual(self.setup_with(card={**CARD, "cuda": 11080}).state()["status"], "driver")


if __name__ == "__main__":
    unittest.main()
