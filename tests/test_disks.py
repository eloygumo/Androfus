"""Unit tests for block device discovery and strict system-disk safety guards."""

from __future__ import annotations

import unittest

from androfus.core.disks import (
    UnsafeDeviceError,
    format_bytes,
    parse_lsblk_json,
    partition_path,
    validate_target_device,
)

SAMPLE_LSBLK = {
    "blockdevices": [
        {
            "name": "nvme0n1",
            "path": "/dev/nvme0n1",
            "size": 1000204886016,
            "model": "Samsung SSD 990 PRO",
            "vendor": "Samsung",
            "tran": "nvme",
            "rm": False,
            "ro": False,
            "hotplug": False,
            "type": "disk",
            "children": [
                {"name": "nvme0n1p1", "path": "/dev/nvme0n1p1", "size": 536870912, "type": "part", "mountpoints": ["/boot/efi"]},
                {"name": "nvme0n1p2", "path": "/dev/nvme0n1p2", "size": 999000000000, "type": "part", "mountpoints": ["/"]},
            ],
        },
        {
            "name": "sda",
            "path": "/dev/sda",
            "size": 2000398934016,
            "model": "ST2000DM008",
            "vendor": "ATA",
            "tran": "sata",
            "rm": False,
            "ro": False,
            "hotplug": False,
            "type": "disk",
            "children": [
                {"name": "sda1", "path": "/dev/sda1", "size": 2000398000000, "type": "part", "mountpoints": ["/mnt/datos"]},
            ],
        },
        {
            "name": "sdb",
            "path": "/dev/sdb",
            "size": 31029460992,
            "model": "Ultra Fit",
            "vendor": "SanDisk",
            "tran": "usb",
            "rm": True,
            "ro": False,
            "hotplug": True,
            "type": "disk",
            "children": [
                {"name": "sdb1", "path": "/dev/sdb1", "size": 31020000000, "type": "part", "fstype": "exfat", "label": "ANDROFUS_ISO", "mountpoints": ["/media/eloygm/ANDROFUS_ISO"]},
            ],
        },
        {
            "name": "sdc",
            "path": "/dev/sdc",
            "size": 16000000000,
            "model": "WriteProtectedUSB",
            "vendor": "Generic",
            "tran": "usb",
            "rm": True,
            "ro": True,
            "hotplug": True,
            "type": "disk",
        },
        {
            "name": "loop0",
            "path": "/dev/loop0",
            "size": 100000000,
            "tran": None,
            "rm": False,
            "ro": True,
            "type": "disk",
        },
    ]
}


class DisksTestCase(unittest.TestCase):
    def test_only_safe_usb_disks_listed(self) -> None:
        devs = parse_lsblk_json(SAMPLE_LSBLK, include_non_usb=False)
        paths = [d.path for d in devs]
        self.assertIn("/dev/sdb", paths)
        self.assertNotIn("/dev/nvme0n1", paths)
        self.assertNotIn("/dev/sda", paths)
        self.assertNotIn("/dev/loop0", paths)

    def test_validate_allows_safe_usb(self) -> None:
        dev = validate_target_device("/dev/sdb", lsblk_payload=SAMPLE_LSBLK)
        self.assertEqual(dev.model, "Ultra Fit")
        self.assertEqual(dev.active_mountpoints, ["/media/eloygm/ANDROFUS_ISO"])

    def test_validate_blocks_system_disk(self) -> None:
        with self.assertRaises(UnsafeDeviceError):
            validate_target_device("/dev/nvme0n1", lsblk_payload=SAMPLE_LSBLK)

    def test_validate_blocks_internal_sata(self) -> None:
        with self.assertRaises(UnsafeDeviceError):
            validate_target_device("/dev/sda", lsblk_payload=SAMPLE_LSBLK)

    def test_validate_blocks_readonly_usb(self) -> None:
        with self.assertRaises(UnsafeDeviceError):
            validate_target_device("/dev/sdc", lsblk_payload=SAMPLE_LSBLK)

    def test_validate_blocks_partition_path(self) -> None:
        with self.assertRaises(UnsafeDeviceError):
            validate_target_device("/dev/sdb1", lsblk_payload=SAMPLE_LSBLK)

    def test_partition_path_naming(self) -> None:
        self.assertEqual(partition_path("/dev/sdb", 1), "/dev/sdb1")
        self.assertEqual(partition_path("/dev/mmcblk0", 2), "/dev/mmcblk0p2")
        self.assertEqual(partition_path("/dev/nvme0n1", 3), "/dev/nvme0n1p3")

    def test_format_bytes(self) -> None:
        self.assertEqual(format_bytes(512), "512 B")
        self.assertEqual(format_bytes(1024 * 1024), "1.00 MiB")


if __name__ == "__main__":
    unittest.main()
