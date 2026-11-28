"""Unit tests for ISO classification, checksum calculation, and Win11 XML generation."""

from __future__ import annotations

import hashlib
import os
import tempfile
import unittest
import xml.etree.ElementTree as ET

from androfus.core.flasher import build_win11_autounattend_xml
from androfus.core.iso import FAT32_MAX_FILE_BYTES, classify_iso_entries, compute_checksum


class IsoAndHashTestCase(unittest.TestCase):
    def test_windows_11_large_wim_detected(self) -> None:
        entries = [
            ("setup.exe", 90000),
            ("sources/boot.wim", 500_000_000),
            ("sources/install.wim", FAT32_MAX_FILE_BYTES + 1024),
        ]
        info = classify_iso_entries("/tmp/Win11_24H2.iso", 6_500_000_000, entries)
        self.assertEqual(info.kind, "windows")
        self.assertTrue(info.has_large_wim)
        self.assertEqual(info.recommended_mode, "windows")

    def test_linux_debian_iso_detected(self) -> None:
        entries = [("live/vmlinuz", 12_000_000), ("live/initrd.img", 40_000_000)]
        info = classify_iso_entries("/tmp/debian-13-live.iso", 3_000_000_000, entries)
        self.assertEqual(info.kind, "linux")
        self.assertEqual(info.recommended_mode, "dd")
        self.assertFalse(info.has_large_wim)

    def test_rescue_iso_detected(self) -> None:
        info = classify_iso_entries("/tmp/clonezilla-live-3.2.iso", 450_000_000, [("live/vmlinuz", 10)])
        self.assertEqual(info.kind, "rescue")
        self.assertEqual(info.recommended_mode, "dd")

    def test_raw_img_detected(self) -> None:
        info = classify_iso_entries("/tmp/raspbian.img", 2_000_000_000, [])
        self.assertEqual(info.kind, "raw_img")
        self.assertEqual(info.recommended_mode, "dd")

    def test_compute_checksum_sha256_and_md5(self) -> None:
        payload = b"Androfus Linux Open Source USB Toolkit" * 1024
        with tempfile.NamedTemporaryFile(delete=False) as tf:
            tf.write(payload)
            path = tf.name
        try:
            events: list[float] = []
            got_sha = compute_checksum(path, "sha256", progress_cb=lambda p, *_: events.append(p))
            self.assertEqual(got_sha, hashlib.sha256(payload).hexdigest())
            self.assertTrue(events and events[-1] == 100.0)

            got_md5 = compute_checksum(path, "md5")
            self.assertEqual(got_md5, hashlib.md5(payload).hexdigest())
        finally:
            os.remove(path)

    def test_win11_autounattend_xml_is_valid_xml(self) -> None:
        xml_str = build_win11_autounattend_xml()
        root = ET.fromstring(xml_str)
        self.assertTrue(root.tag.endswith("unattend"))
        self.assertIn("BypassTPMCheck", xml_str)
        self.assertIn("BypassSecureBootCheck", xml_str)
        self.assertIn("BypassRAMCheck", xml_str)
        self.assertIn("BypassNRO", xml_str)


if __name__ == "__main__":
    unittest.main()
