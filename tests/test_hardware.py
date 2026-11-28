"""Unit tests for ADB / Fastboot parsers and main CLI utilities."""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout

from androfus.core.adb_lab import parse_adb_devices, parse_fastboot_devices
from androfus.main import main as cli_main


class HardwareAndCliTestCase(unittest.TestCase):
    def test_parse_adb_devices(self) -> None:
        sample = (
            "List of devices attached\n"
            "4B121FDAP00012         device usb:1-2 product:komodo model:Pixel_10_Pro device:komodo transport_id:1\n"
            "emulator-5554          unauthorized\n"
        )
        devs = parse_adb_devices(sample)
        self.assertEqual(len(devs), 2)
        self.assertEqual(devs[0].serial, "4B121FDAP00012")
        self.assertEqual(devs[0].model, "Pixel 10 Pro")
        self.assertEqual(devs[1].state, "unauthorized")

    def test_parse_fastboot_devices(self) -> None:
        sample = "4B121FDAP00012\tfastboot\n"
        devs = parse_fastboot_devices(sample)
        self.assertEqual(len(devs), 1)
        self.assertEqual(devs[0].mode, "fastboot")

    def test_cli_inspect_and_hash(self) -> None:
        with tempfile.NamedTemporaryFile(suffix=".img", delete=False) as tf:
            tf.write(b"TEST_IMAGE")
            img_path = tf.name
        try:
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli_main(["--inspect", img_path])
            self.assertEqual(rc, 0)
            parsed = json.loads(buf.getvalue())
            self.assertEqual(parsed["kind"], "raw_img")

            buf2 = io.StringIO()
            with redirect_stdout(buf2):
                rc2 = cli_main(["--hash", img_path])
            self.assertEqual(rc2, 0)
            self.assertIn(img_path, buf2.getvalue())
        finally:
            os.remove(img_path)


if __name__ == "__main__":
    unittest.main()
