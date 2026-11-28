"""Unit tests for Androy MultiBoot GRUB2 configuration and ISO manager."""

from __future__ import annotations

import os
import tempfile
import unittest

from androfus.core.multiboot import (
    copy_iso_to_multiboot,
    generate_grub_cfg,
    list_multiboot_isos,
)


class MultiBootTestCase(unittest.TestCase):
    def test_generate_grub_cfg_contains_expected_entries(self) -> None:
        cfg = generate_grub_cfg("MY_MULTI")
        self.assertIn('search --no-floppy --set=isopart --label "MY_MULTI"', cfg)
        self.assertIn("insmod exfat", cfg)
        self.assertIn("insmod loopback", cfg)
        self.assertIn("/isos/*.iso", cfg)
        self.assertIn("(loop)/casper/vmlinuz", cfg)
        self.assertIn("(loop)/live/vmlinuz", cfg)
        self.assertIn("fwsetup", cfg)

    def test_copy_and_list_multiboot_isos(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src_iso = os.path.join(tmp, "debian-test.iso")
            with open(src_iso, "wb") as fh:
                fh.write(b"\x00" * 4096)

            usb_mount = os.path.join(tmp, "usb_mount")
            os.makedirs(usb_mount)
            self.assertEqual(list_multiboot_isos(usb_mount), [])

            dst = copy_iso_to_multiboot(src_iso, usb_mount)
            self.assertTrue(os.path.isfile(dst))
            listed = list_multiboot_isos(usb_mount)
            self.assertEqual(listed, [("debian-test.iso", 4096)])


if __name__ == "__main__":
    unittest.main()
