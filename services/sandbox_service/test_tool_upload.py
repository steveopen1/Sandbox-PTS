"""Unit tests for upload-scratch cleanup helpers (stdlib unittest)."""

from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path

from sandbox_service.app import _is_upload_temp, _purge_stale_upload_parts


class UploadScratchCleanupTests(unittest.TestCase):
    def test_identifies_only_scratch_files(self):
        self.assertTrue(_is_upload_temp(".upload-abc123.part"))
        self.assertFalse(_is_upload_temp("wordlists/rockyou.txt"))
        self.assertFalse(_is_upload_temp("poc/.upload-not-part.txt"))
        self.assertFalse(_is_upload_temp("poc/upload-abc.part"))

    def test_purges_only_old_scratch_files_recursively(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "poc").mkdir()
            old = root / "poc" / ".upload-old.part"
            fresh = root / ".upload-fresh.part"
            real = root / "poc" / "real.sh"
            old.write_bytes(b"stale")
            fresh.write_bytes(b"in-progress")
            real.write_bytes(b"#!/bin/sh\n")
            old_time = time.time() - 7200
            os.utime(old, (old_time, old_time))
            removed = _purge_stale_upload_parts(root, max_age_s=3600)
            self.assertEqual(removed, 1)
            self.assertFalse(old.exists())
            self.assertTrue(fresh.exists())  # a concurrent in-flight upload is never touched
            self.assertTrue(real.exists())
            self.assertEqual(real.read_bytes(), b"#!/bin/sh\n")


if __name__ == "__main__":
    unittest.main(verbosity=2)
