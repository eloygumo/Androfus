"""Comprehensive tests for all 23 Linux Androfus modules and privileged helper ops."""

from __future__ import annotations

import base64
import io
import json
import os
import tempfile
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stderr, redirect_stdout

from androfus.core.benchmark_lab import run_fake_capacity_test, run_usb_benchmark
from androfus.core.disk_lab import wipe_free_space
from androfus.core.image_tools import shrink_and_compress_image
from androfus.core.kernel_lab import list_usb_descriptors, read_power_and_thermals, run_system_self_test
from androfus.core.nfc_lab import decode_ndef_message, encode_ndef_text, encode_ndef_uri
from androfus.core.os_downloader import OS_CATALOG, download_iso, list_os_catalog
from androfus.core.script_lab import run_script
from androfus.core.sector_lab import decode_sector_signatures, format_hex_dump, read_file_or_device_sectors
from androfus.core.security_lab import (
    apply_autorun_vaccine,
    check_autorun_vaccine,
    list_usb_hid_devices,
    quarantine_files,
    scan_usb_malware,
)
from androfus.core.storage_tools import (
    analyze_storage,
    apply_batch_rename,
    clean_usb_junk,
    delete_files,
    find_duplicates,
    preview_batch_rename,
    scan_usb_junk,
)
from androfus.core.vault_lab import VaultError, decrypt_from_vault, encrypt_to_vault
from androfus.core.vm_lab import VmCapabilities, build_qemu_command
from androfus.core.wifi_server import WifiUsbServer
from androfus.helper import main as helper_main


class FullSuiteTestCase(unittest.TestCase):
    def test_os_catalog_and_downloader_validation(self) -> None:
        self.assertGreaterEqual(len(OS_CATALOG), 8)
        rescue = list_os_catalog("Rescue & Backup")
        self.assertTrue(any(e.id == "clonezilla" for e in rescue))
        with self.assertRaises(ValueError):
            download_iso("ftp://invalid.example.com/a.iso", "/tmp/a.iso")

    def test_qemu_command_builder(self) -> None:
        caps = VmCapabilities(qemu_path="/usr/bin/qemu-system-x86_64", kvm_available=True, ovmf_code_path="/usr/share/OVMF/OVMF_CODE.fd")
        cmd_iso = build_qemu_command("/tmp/debian.iso", "iso", ram_mb=4096, cpus=4, uefi=True, enable_kvm=True, caps=caps)
        self.assertIn("-enable-kvm", cmd_iso)
        self.assertIn("-cdrom", cmd_iso)
        self.assertTrue(any("OVMF_CODE" in x for x in cmd_iso))

        cmd_usb = build_qemu_command("/dev/sdb", "usb", uefi=False, enable_kvm=False, caps=caps)
        self.assertIn("-cpu", cmd_usb)
        self.assertIn("qemu64", cmd_usb)
        self.assertTrue(any("readonly=on" in x for x in cmd_usb))

    def test_image_shrink_trim_and_compress(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "disk.img")
            with open(src, "wb") as fh:
                fh.write(b"HEADER_DATA" * 100 + (b"\x00" * 65536))
            trimmed = os.path.join(tmp, "trimmed.img")
            res_trim = shrink_and_compress_image(src, trimmed, method="trim")
            self.assertLess(int(res_trim["dst_size"]), int(res_trim["src_size"]))

            gz_out = os.path.join(tmp, "disk.img.gz")
            res_gz = shrink_and_compress_image(src, gz_out, method="gzip")
            self.assertTrue(os.path.isfile(gz_out))
            self.assertLess(int(res_gz["dst_size"]), int(res_gz["src_size"]))

    def test_hex_sector_and_signature_decoder(self) -> None:
        mbr = bytearray(512)
        mbr[0:4] = b"\xFA\x31\xC0\x8E"
        mbr[510:512] = b"\x55\xAA"
        sigs_mbr = decode_sector_signatures(bytes(mbr), lba=0)
        self.assertTrue(any("0x55AA" in s for s in sigs_mbr))

        gpt = b"EFI PART" + b"\x00" * 504
        self.assertTrue(any("GPT Header" in s for s in decode_sector_signatures(gpt, lba=1)))
        self.assertTrue(any("ISO9660" in s for s in decode_sector_signatures(b"\x01CD001" + b"\x00" * 506, lba=16)))

        with tempfile.NamedTemporaryFile(delete=False) as tf:
            tf.write(mbr)
            p = tf.name
        try:
            read_res = read_file_or_device_sectors(p, lba=0, count=1)
            self.assertEqual(len(read_res.raw_bytes), 512)
            self.assertIn("55 AA", read_res.hex_dump)
            self.assertIn("00000000", format_hex_dump(bytes(mbr[:16])))
        finally:
            os.remove(p)

    def test_benchmark_and_fake_capacity_and_free_space_wipe(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bench = run_usb_benchmark(tmp, size_mb=4)
            self.assertGreater(bench.write_mb_s, 0.0)
            self.assertGreater(bench.read_mb_s, 0.0)

            fake = run_fake_capacity_test(tmp, size_mb=4, block_mb=1)
            self.assertTrue(fake.authentic)
            self.assertEqual(fake.corrupted_blocks, 0)

            wipe = wipe_free_space(tmp, mode="zero", max_mb=2)
            self.assertGreater(int(wipe["bytes_overwritten"]), 0)
            # Ensure temp files were cleaned up
            self.assertEqual(os.listdir(tmp), [])

    def test_storage_analyzer_duplicates_cleaner_and_renamer(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            a = os.path.join(tmp, "alpha.txt")
            b = os.path.join(tmp, "beta.txt")
            junk = os.path.join(tmp, ".DS_Store")
            for p, content in [(a, b"DUPLICATE_PAYLOAD_12345"), (b, b"DUPLICATE_PAYLOAD_12345"), (junk, b"junk")]:
                with open(p, "wb") as fh:
                    fh.write(content)

            rep = analyze_storage(tmp)
            self.assertEqual(rep.file_count, 3)

            groups, reclaim = find_duplicates(tmp, min_size=5)
            self.assertEqual(len(groups), 1)
            self.assertEqual(reclaim, len(b"DUPLICATE_PAYLOAD_12345"))
            deleted_dups, errs = delete_files([groups[0].paths[1]])
            self.assertEqual(deleted_dups, 1)
            self.assertEqual(errs, [])

            found_junk = scan_usb_junk(tmp)
            self.assertEqual(len(found_junk), 1)
            cleaned, _ = clean_usb_junk([p for p, _ in found_junk])
            self.assertEqual(cleaned, 1)

            plan = preview_batch_rename(tmp, prefix="pre_", number_seq=True)
            self.assertEqual(len(plan), 1)
            renamed, _ = apply_batch_rename(plan)
            self.assertEqual(renamed, 1)
            self.assertTrue(os.path.isfile(os.path.join(tmp, "pre_alpha_001.txt")))

    def test_androvault_file_and_folder_encryption(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            plain = os.path.join(tmp, "secret.txt")
            with open(plain, "wb") as fh:
                fh.write(b"TOP SECRET ANDROFUS KEY")
            avlt = os.path.join(tmp, "secret.txt.avlt")
            encrypt_to_vault(plain, avlt, "Str0ngPass!")

            with self.assertRaises(VaultError):
                decrypt_from_vault(avlt, os.path.join(tmp, "bad"), "WrongPass")

            out_dir = os.path.join(tmp, "restored")
            res = decrypt_from_vault(avlt, out_dir, "Str0ngPass!")
            with open(str(res["output"]), "rb") as fh:
                self.assertEqual(fh.read(), b"TOP SECRET ANDROFUS KEY")

            # Folder vault roundtrip
            src_dir = os.path.join(tmp, "my_folder")
            os.makedirs(src_dir)
            with open(os.path.join(src_dir, "note.md"), "w", encoding="utf-8") as fh:
                fh.write("# Secret Folder")
            dir_avlt = os.path.join(tmp, "folder.avlt")
            encrypt_to_vault(src_dir, dir_avlt, "FolderPass99")
            res_dir = decrypt_from_vault(dir_avlt, os.path.join(tmp, "out_folder"), "FolderPass99")
            self.assertTrue(os.path.isfile(os.path.join(str(res_dir["output"]), "note.md")))

    def test_security_vaccine_malware_quarantine_and_hid(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(check_autorun_vaccine(tmp), "UNPROTECTED")
            # Place suspicious file + autorun file
            sus_autorun = os.path.join(tmp, "autorun.inf")
            sus_exe = os.path.join(tmp, "invoice.pdf.exe")
            with open(sus_autorun, "w", encoding="utf-8") as fh:
                fh.write("[AutoRun]\nopen=evil.exe\n")
            with open(sus_exe, "wb") as fh:
                fh.write(b"MZ_FAKE")

            self.assertEqual(check_autorun_vaccine(tmp), "SUSPICIOUS_FILE")
            findings = scan_usb_malware(tmp)
            self.assertGreaterEqual(len(findings), 2)
            moved, _ = quarantine_files(tmp, [sus_exe])
            self.assertEqual(moved, 1)
            self.assertFalse(os.path.exists(sus_exe))

            vac = apply_autorun_vaccine(tmp)
            self.assertEqual(vac["status"], "VACCINATED")
            self.assertEqual(check_autorun_vaccine(tmp), "VACCINATED")
            # Ensure sysfs HID enumeration runs cleanly without crashing
            self.assertIsInstance(list_usb_hid_devices(), list)

    def test_wifi_usb_http_server_with_and_without_pin(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "hello.txt"), "w", encoding="utf-8") as fh:
                fh.write("Androfus WiFi Payload")

            srv = WifiUsbServer(tmp, host="127.0.0.1", port=0, pin="4321")
            url = srv.start()
            try:
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(url, timeout=5)
                self.assertEqual(ctx.exception.code, 401)

                token = base64.b64encode(b"androfus:4321").decode("ascii")
                req = urllib.request.Request(f"{url}hello.txt", headers={"Authorization": f"Basic {token}"})
                with urllib.request.urlopen(req, timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertEqual(resp.read().decode("utf-8"), "Androfus WiFi Payload")
            finally:
                srv.stop()

    def test_kernel_triage_scripts_and_ndef(self) -> None:
        self.assertIsInstance(list_usb_descriptors(), list)
        pt = read_power_and_thermals()
        self.assertIn("thermals", pt)
        checks = run_system_self_test()
        self.assertTrue(any(c.name == "lsblk" and c.status == "OK" for c in checks))

        rc, out = run_script("echo ANDROFUS_SCRIPT_OK")
        self.assertEqual(rc, 0)
        self.assertEqual(out.strip(), "ANDROFUS_SCRIPT_OK")

        uri_bytes = encode_ndef_uri("https://github.com/eloygumo/Androfus")
        dec_uri = decode_ndef_message(uri_bytes)
        self.assertEqual(dec_uri[0].record_type, "U")
        self.assertEqual(dec_uri[0].payload_text, "https://github.com/eloygumo/Androfus")

        txt_bytes = encode_ndef_text("Hola Androfus", lang="es")
        dec_txt = decode_ndef_message(txt_bytes)
        self.assertEqual(dec_txt[0].record_type, "T")
        self.assertEqual(dec_txt[0].payload_text, "[es] Hola Androfus")

    def test_new_helper_subcommands_dry_run_and_safety(self) -> None:
        commands = [
            ["secure-wipe", "--device", "/dev/sdX", "--mode", "dod3", "--dry-run"],
            ["read-sector", "--device", "/dev/sdX", "--lba", "0", "--dry-run"],
            ["partition-table", "--device", "/dev/sdX", "--scheme", "gpt", "--dry-run"],
            ["partition-add", "--device", "/dev/sdX", "--fs", "fat32", "--dry-run"],
            ["partition-delete", "--device", "/dev/sdX", "--number", "1", "--dry-run"],
            ["mount-ro", "--source", "/tmp/a.iso", "--mountpoint", "/mnt/androfus_ro", "--loop", "--dry-run"],
            ["unmount-path", "--mountpoint", "/mnt/androfus_ro", "--dry-run"],
        ]
        for cmd in commands:
            out_buf = io.StringIO()
            err_buf = io.StringIO()
            with redirect_stdout(out_buf), redirect_stderr(err_buf):
                rc = helper_main(cmd)
            self.assertEqual(rc, 0, msg=f"Failed dry-run {cmd}")
            last = json.loads(out_buf.getvalue().splitlines()[-1])
            self.assertTrue(last["ok"])

        # Refuse unsafe path when not dry-run
        out_buf = io.StringIO()
        err_buf = io.StringIO()
        with redirect_stdout(out_buf), redirect_stderr(err_buf):
            rc_bad = helper_main(["secure-wipe", "--device", "/etc/passwd", "--mode", "zero"])
        self.assertEqual(rc_bad, 2)


if __name__ == "__main__":
    unittest.main()
