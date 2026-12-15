from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from subprocess import CompletedProcess
from unittest.mock import patch

import delivery


class DeliveryTests(unittest.TestCase):
    def test_ego_status_streams(self):
        for status in ("retry", "sent", "blocked", "uncertain"):
            for out, err in [(status, ""), ("", status + "\n\n")]:
                self.assertEqual(delivery.browser_status(CompletedProcess([], 0, out, err)), status)
        for proc in (CompletedProcess([], 0, "sent", "retry"),
                     CompletedProcess([], 1, "", "retry"),
                     CompletedProcess([], 0, "", "")):
            self.assertEqual(delivery.browser_status(proc), "uncertain")

    def test_start_before_first_dispatch(self):
        with TemporaryDirectory() as tmp, patch.object(delivery.scheduler, "LEDGER"):
            delivery.run(Path(tmp), "unused")
            self.assertFalse((Path(tmp) / "bindings.sqlite").exists())

    def test_explicit_exports_only(self):
        with TemporaryDirectory() as tmp, TemporaryDirectory() as staging:
            state = Path(tmp)
            token, prompt = delivery.prepare(state, "截图回传")
            folder = state / "outbox" / token
            self.assertIn(str(folder), prompt)
            (folder / "image.png").write_bytes(b"test")
            files = delivery.stage(folder, Path(staging))
            self.assertEqual([Path(f).read_bytes() for f in files], [b"test"])
            (folder / "link.png").symlink_to(folder / "image.png")
            with self.assertRaises(OSError):
                delivery.stage(folder, Path(staging))
