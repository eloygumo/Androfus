"""End-to-end tests for privileged helper CLI (dry-run & safety refusal)."""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from androfus.helper import main as helper_main


class HelperDryRunTestCase(unittest.TestCase):
    def _run_helper(self, argv: list[str]) -> tuple[int, list[dict]]:
        out_buf = io.StringIO()
        err_buf = io.StringIO()
        with redirect_stdout(out_buf), redirect_stderr(err_buf):
            code = helper_main(argv)
        events = [json.loads(line) for line in out_buf.getvalue().splitlines() if line.strip()]
        return code, events

    def test_flash_raw_and_windows_dry_run(self) -> None:
        with tempfile.NamedTemporaryFile(suffix=".iso", delete=False) as tf:
            tf.write(b"ISO9660_DUMMY_PAYLOAD" * 64)
            iso_path = tf.name
        try:
            code, events = self._run_helper(["flash-raw", "--iso", iso_path, "--device", "/dev/sdX", "--dry-run"])
            self.assertEqual(code, 0)
            self.assertTrue(events[-1]["ok"])

            code_w, events_w = self._run_helper([
                "flash-windows", "--iso", iso_path, "--device", "/dev/sdX", "--scheme", "gpt", "--dry-run"
            ])
            self.assertEqual(code_w, 0)
            self.assertTrue(events_w[-1]["ok"])
        finally:
            os.remove(iso_path)

    def test_multiboot_format_scan_clone_dry_run(self) -> None:
        for cmd in [
            ["create-multiboot", "--device", "/dev/sdX", "--fs", "exfat", "--dry-run"],
            ["format", "--device", "/dev/sdX", "--fs", "fat32", "--scheme", "mbr", "--dry-run"],
            ["scan-badblocks", "--device", "/dev/sdX", "--dry-run"],
            ["clone-to-img", "--device", "/dev/sdX", "--output", "/tmp/test.img", "--dry-run"],
        ]:
            code, events = self._run_helper(cmd)
            self.assertEqual(code, 0, msg=f"Failed for {cmd}")
            self.assertTrue(events[-1]["ok"])

    def test_unsafe_device_refused_without_dry_run(self) -> None:
        code, events = self._run_helper(["format", "--device", "/etc/passwd", "--fs", "exfat"])
        self.assertEqual(code, 2)
        self.assertFalse(events[-1]["ok"])

        with patch("shutil.which", return_value=None):
            code2, events2 = self._run_helper(["format", "--device", "/etc/passwd", "--fs", "exfat"])
        self.assertEqual(code2, 2)
        self.assertFalse(events2[-1]["ok"])


if __name__ == "__main__":
    unittest.main()
