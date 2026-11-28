"""Comprehensive tests for all 15 Androfus USB Suite modules, AndroVault Ultra & privileged helper."""

from __future__ import annotations

import base64
import gzip
import io
import json
import os
import struct
import tempfile
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

try:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
except ImportError:
    AESGCM = None  # type: ignore[assignment]

from androfus.core.backup_lab import clone_with_error_recovery, incremental_file_backup
from androfus.core.benchmark_lab import (
    compare_benchmarks,
    load_benchmark_history,
    run_fake_capacity_test,
    run_full_benchmark_suite,
    run_usb_benchmark,
    save_benchmark_record,
)
from androfus.core.config import DEFAULT_APP_NAME, get_app_name, sanitize_app_name, set_app_name
from androfus.core.dev_tools_lab import generate_udev_rule
from androfus.core.disk_lab import SUPPORTED_FILESYSTEMS, list_supported_filesystems, wipe_free_space
from androfus.core.flasher import format_eta, open_decompressed_image_stream
from androfus.core.image_tools import shrink_and_compress_image
from androfus.core.iso import classify_iso_entries, detect_compression
from androfus.core.kernel_lab import list_usb_descriptors, read_power_and_thermals, run_system_self_test
from androfus.core.multiboot import (
    copy_iso_to_multiboot,
    create_distro_persistence_file,
    list_multiboot_isos,
    remove_multiboot_iso,
    validate_multiboot_iso,
)
from androfus.core.os_downloader import OS_CATALOG, download_iso, list_os_catalog
from androfus.core.partition_lab import parse_parted_free_output
from androfus.core.recovery_lab import carve_recoverable_files, export_recovery_report, scan_lost_partitions
from androfus.core.reports_lab import collect_full_system_report, export_report
from androfus.core.script_lab import run_script
from androfus.core.sector_lab import (
    compare_binary_images,
    decode_sector_signatures,
    format_hex_dump,
    read_file_or_device_sectors,
)
from androfus.core.security_lab import (
    apply_autorun_vaccine,
    authorize_vid_pid,
    block_vid_pid,
    check_autorun_vaccine,
    list_usb_hid_devices,
    load_usb_policy,
    quarantine_files,
    scan_usb_malware,
)
from androfus.core.serial_lab import detect_chipset_from_hwid
from androfus.core.storage_tools import (
    analyze_storage,
    apply_batch_rename,
    clean_usb_junk,
    delete_files,
    find_duplicates,
    preview_batch_rename,
    scan_usb_junk,
)
from androfus.core.task_queue import TaskQueueManager
from androfus.core.vault_lab import (
    MAGIC_GCM_V1,
    MAGIC_ULTRA_V2,
    VaultError,
    _derive_v1_key,
    decrypt_from_vault,
    encrypt_to_vault,
)
from androfus.core.wifi_server import WifiUsbServer
from androfus.helper import main as helper_main


class FullSuiteTestCase(unittest.TestCase):
    def test_config_custom_app_name(self) -> None:
        with tempfile.TemporaryDirectory() as cfg_tmp, patch.dict(os.environ, {"XDG_CONFIG_HOME": cfg_tmp}, clear=False):
            self.assertEqual(get_app_name(), DEFAULT_APP_NAME)
            self.assertEqual(sanitize_app_name("   "), DEFAULT_APP_NAME)
            saved = set_app_name("  AndroUSB Studio Pro  ")
            self.assertEqual(saved, "AndroUSB Studio Pro")
            self.assertEqual(get_app_name(), "AndroUSB Studio Pro")

    def test_os_catalog_and_downloader_validation(self) -> None:
        self.assertGreaterEqual(len(OS_CATALOG), 8)
        rescue = list_os_catalog("Rescue & Backup")
        self.assertTrue(any(e.id == "clonezilla" for e in rescue))
        with self.assertRaises(ValueError):
            download_iso("ftp://invalid.example.com/a.iso", "/tmp/a.iso")

    def test_compressed_image_stream_eta_and_secure_boot_detection(self) -> None:
        self.assertEqual(format_eta(65), "01:05")
        self.assertEqual(format_eta(-1), "--:--")
        self.assertEqual(detect_compression("ubuntu.img.gz"), "gzip")
        self.assertEqual(detect_compression("arch.iso.zst"), "zstd")

        with tempfile.TemporaryDirectory() as tmp:
            gz_path = os.path.join(tmp, "disk.img.gz")
            with gzip.open(gz_path, "wb") as gz:
                gz.write(b"DECOMPRESSED_PAYLOAD_OK")
            with open_decompressed_image_stream(gz_path) as (stream, _hint):
                self.assertEqual(stream.read(), b"DECOMPRESSED_PAYLOAD_OK")

        info = classify_iso_entries(
            "/tmp/ubuntu-24.04-desktop-amd64.iso",
            1024 * 1024 * 700,
            [("efi/boot/bootx64.efi", 500000), ("efi/boot/mmx64.efi", 400000), ("casper/vmlinuz", 10000000)],
        )
        self.assertTrue(info.secure_boot_capable)
        self.assertEqual(info.os_family, "Ubuntu")

    def test_multiboot_categories_remove_and_persistence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            iso = os.path.join(tmp, "tiny.iso")
            with open(iso, "wb") as fh:
                fh.write(b"\x00" * 32768 + b"\x01CD001" + b"\x00" * 2048)

            ok, _msg = validate_multiboot_iso(iso)
            self.assertTrue(ok)

            dst = copy_iso_to_multiboot(iso, tmp, category="Linux")
            self.assertTrue(os.path.isfile(dst))

            listed = list_multiboot_isos(tmp)
            self.assertEqual(len(listed), 1)
            self.assertEqual(listed[0][0], os.path.join("Linux", "tiny.iso"))

            with self.assertRaises(ValueError):
                remove_multiboot_iso(tmp, "../../etc/passwd")
            self.assertTrue(remove_multiboot_iso(tmp, os.path.join("Linux", "tiny.iso")))
            self.assertEqual(list_multiboot_isos(tmp), [])

            pers = create_distro_persistence_file(tmp, "ubuntu.iso", size_mb=256, dry_run=True)
            self.assertTrue(pers["dry_run"])

    def test_partition_parser_and_12_filesystems(self) -> None:
        sample = (
            "BYT;\n"
            "/dev/sdz:16000000000B:scsi:512:512:gpt:SanDisk Ultra:;\n"
            "1:1048576B:8000000000B:7998951424B:fat32:EFI:boot, esp;\n"
            "1:8000001024B:15998000000B:7997998976B:free;\n"
        )
        scheme, segments = parse_parted_free_output(sample)
        self.assertEqual(scheme, "GPT")
        self.assertEqual(len(segments), 2)
        self.assertFalse(segments[0].is_free)
        self.assertTrue(segments[1].is_free)

        fs_ids = {f["id"] for f in SUPPORTED_FILESYSTEMS}
        self.assertEqual(
            fs_ids,
            {"fat16", "fat32", "exfat", "ntfs", "ext2", "ext3", "ext4", "btrfs", "xfs", "f2fs", "udf", "swap"},
        )
        listed = list_supported_filesystems()
        self.assertEqual(len(listed), 12)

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

    def test_hex_sector_signature_decoder_and_binary_comparator(self) -> None:
        mbr = bytearray(512)
        mbr[0:4] = b"\xFA\x31\xC0\x8E"
        mbr[510:512] = b"\x55\xAA"
        sigs_mbr = decode_sector_signatures(bytes(mbr), lba=0)
        self.assertTrue(any("0x55AA" in s for s in sigs_mbr))

        gpt = b"EFI PART" + b"\x00" * 504
        self.assertTrue(any("GPT Header" in s for s in decode_sector_signatures(gpt, lba=1)))
        self.assertTrue(any("ISO9660" in s for s in decode_sector_signatures(b"\x01CD001" + b"\x00" * 506, lba=16)))

        with tempfile.TemporaryDirectory() as tmp:
            p1 = os.path.join(tmp, "a.img")
            p2 = os.path.join(tmp, "b.img")
            with open(p1, "wb") as fh:
                fh.write(mbr)
            mod = bytearray(mbr)
            mod[10] = 0xEE
            with open(p2, "wb") as fh:
                fh.write(mod)

            read_res = read_file_or_device_sectors(p1, lba=0, count=1)
            self.assertEqual(len(read_res.raw_bytes), 512)
            self.assertIn("55 AA", read_res.hex_dump)
            self.assertIn("00000000", format_hex_dump(bytes(mbr[:16])))

            cmp_same = compare_binary_images(p1, p1)
            self.assertTrue(cmp_same["identical"])
            cmp_diff = compare_binary_images(p1, p2)
            self.assertFalse(cmp_diff["identical"])
            self.assertEqual(cmp_diff["first_diffs"][0][0], 10)  # type: ignore[index]

    def test_benchmark_suite_history_fake_capacity_and_free_space_wipe(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_home = os.path.join(tmp, "cfg")
            usb_dir = os.path.join(tmp, "usb")
            os.makedirs(usb_dir)
            with patch.dict(os.environ, {"XDG_CONFIG_HOME": cfg_home}, clear=False):
                bench = run_usb_benchmark(usb_dir, size_mb=2)
                self.assertGreater(bench.write_mb_s, 0.0)
                self.assertGreater(bench.read_mb_s, 0.0)

                full = run_full_benchmark_suite(usb_dir, size_mb=4, label="USB A")
                self.assertGreater(full.seq_read_mb_s, 0.0)
                self.assertGreater(full.rnd4k_read_iops, 0.0)
                hist = load_benchmark_history()
                self.assertGreaterEqual(len(hist), 1)
                save_benchmark_record(full)
                hist2 = load_benchmark_history()
                self.assertEqual(len(hist2), len(hist) + 1)
                cmp_txt = compare_benchmarks(hist2[0], hist2[1])
                self.assertIn("USB A", cmp_txt)

                fake = run_fake_capacity_test(usb_dir, size_mb=2, block_mb=1)
                self.assertTrue(fake.authentic)
                self.assertEqual(fake.corrupted_blocks, 0)

                wipe = wipe_free_space(usb_dir, mode="zero", max_mb=1)
                self.assertGreater(int(wipe["bytes_overwritten"]), 0)
                self.assertEqual(os.listdir(usb_dir), [])

    def test_resumable_clone_incremental_backup_and_recovery_carving(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src_img = os.path.join(tmp, "damaged.img")
            # Build image with GPT header at LBA 1 + PNG & PDF embedded
            blob = bytearray(65536)
            blob[512:520] = b"EFI PART"
            blob[2048:2064] = b"\x89PNG\r\n\x1a\nPAYLOADIEND\xaeB\x60\x82"[:16]
            png_payload = b"\x89PNG\r\n\x1a\nTESTDATA_IEND\xaeB\x60\x82"
            blob[4096 : 4096 + len(png_payload)] = png_payload
            pdf_payload = b"%PDF-1.4 TEST %%EOF"
            blob[8192 : 8192 + len(pdf_payload)] = pdf_payload
            with open(src_img, "wb") as fh:
                fh.write(blob)

            # Fault-tolerant resumable clone
            dst_img = os.path.join(tmp, "rescued.img")
            map_file = os.path.join(tmp, "rescue.map")
            res1 = clone_with_error_recovery(src_img, dst_img, map_file, block_size=16384)
            self.assertFalse(res1["resumed"])
            self.assertTrue(os.path.isfile(map_file))
            self.assertEqual(res1["bytes_cloned"], len(blob))

            # Incremental backup
            b_src = os.path.join(tmp, "bsrc")
            b_dst = os.path.join(tmp, "bdst")
            os.makedirs(b_src)
            with open(os.path.join(b_src, "doc.txt"), "w", encoding="utf-8") as fh:
                fh.write("backup")
            inc = incremental_file_backup(b_src, b_dst)
            self.assertTrue(os.path.isfile(os.path.join(b_dst, "doc.txt")))
            self.assertIn("engine", inc)

            # Recovery carving + lost partition scan + report export
            carve_dir = os.path.join(tmp, "carved")
            carved = carve_recoverable_files(src_img, max_mb=1, output_dir=carve_dir)
            kinds = {c.kind for c in carved}
            self.assertIn("PNG", kinds)
            self.assertIn("PDF", kinds)
            parts = scan_lost_partitions(src_img, max_mb=1)
            self.assertTrue(any(p["type"] == "GPT Header" for p in parts))
            rep_json = os.path.join(tmp, "rec.json")
            export_recovery_report(carved, parts, rep_json)
            self.assertTrue(os.path.isfile(rep_json))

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

    @unittest.skipIf(AESGCM is None, "python3-cryptography not installed")
    def test_androvault_ultra_v2_and_v1_compat(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            plain = os.path.join(tmp, "secret.txt")
            with open(plain, "wb") as fh:
                fh.write(b"TOP SECRET ANDROFUS ULTRA KEY")
            avlt = os.path.join(tmp, "secret.txt.avlt")
            info = encrypt_to_vault(plain, avlt, "Str0ngPass!")
            self.assertIn("AndroVault-Ultra-v2", str(info["cipher"]))
            with open(avlt, "rb") as fh:
                self.assertEqual(fh.read(12), MAGIC_ULTRA_V2)

            with self.assertRaises(VaultError):
                decrypt_from_vault(avlt, os.path.join(tmp, "bad"), "WrongPass")

            out_dir = os.path.join(tmp, "restored")
            res = decrypt_from_vault(avlt, out_dir, "Str0ngPass!")
            with open(str(res["output"]), "rb") as fh:
                self.assertEqual(fh.read(), b"TOP SECRET ANDROFUS ULTRA KEY")

            # Folder vault roundtrip
            src_dir = os.path.join(tmp, "my_folder")
            os.makedirs(src_dir)
            with open(os.path.join(src_dir, "note.md"), "w", encoding="utf-8") as fh:
                fh.write("# Secret Folder")
            dir_avlt = os.path.join(tmp, "folder.avlt")
            encrypt_to_vault(src_dir, dir_avlt, "FolderPass99")
            res_dir = decrypt_from_vault(dir_avlt, os.path.join(tmp, "out_folder"), "FolderPass99")
            self.assertTrue(os.path.isfile(os.path.join(str(res_dir["output"]), "note.md")))

            # Legacy v1 container backward compatibility
            legacy_avlt = os.path.join(tmp, "legacy.avlt")
            salt = os.urandom(16)
            nonce = os.urandom(12)
            key = _derive_v1_key("LegacyPass1", salt)
            nm = b"legacy.txt"
            env = struct.pack(">?H", False, len(nm)) + nm + b"LEGACY_V1_DATA"
            ct = AESGCM(key).encrypt(nonce, env, MAGIC_GCM_V1)
            with open(legacy_avlt, "wb") as fh:
                fh.write(MAGIC_GCM_V1 + salt + nonce + ct)
            v1_out = decrypt_from_vault(legacy_avlt, os.path.join(tmp, "v1_out"), "LegacyPass1")
            with open(str(v1_out["output"]), "rb") as fh:
                self.assertEqual(fh.read(), b"LEGACY_V1_DATA")

    def test_security_policy_vaccine_malware_quarantine_and_hid(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_home = os.path.join(tmp, "cfg")
            usb_mp = os.path.join(tmp, "usb")
            os.makedirs(usb_mp)
            with patch.dict(os.environ, {"XDG_CONFIG_HOME": cfg_home}, clear=False):
                authorize_vid_pid("0781:5581", "My SanDisk")
                block_vid_pid("1234:abcd", "Untrusted")
                pol = load_usb_policy()
                self.assertIn("0781:5581", pol["authorized"])
                self.assertIn("1234:abcd", pol["blocked"])

            self.assertEqual(check_autorun_vaccine(usb_mp), "UNPROTECTED")
            sus_autorun = os.path.join(usb_mp, "autorun.inf")
            sus_exe = os.path.join(usb_mp, "invoice.pdf.exe")
            with open(sus_autorun, "w", encoding="utf-8") as fh:
                fh.write("[AutoRun]\nopen=evil.exe\n")
            with open(sus_exe, "wb") as fh:
                fh.write(b"MZ_FAKE")

            self.assertEqual(check_autorun_vaccine(usb_mp), "SUSPICIOUS_FILE")
            findings = scan_usb_malware(usb_mp)
            self.assertGreaterEqual(len(findings), 2)
            moved, _ = quarantine_files(usb_mp, [sus_exe])
            self.assertEqual(moved, 1)
            self.assertFalse(os.path.exists(sus_exe))

            vac = apply_autorun_vaccine(usb_mp)
            self.assertEqual(vac["status"], "VACCINATED")
            self.assertEqual(check_autorun_vaccine(usb_mp), "VACCINATED")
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

    def test_serial_chipsets_devtools_reports_taskqueue_and_kernel(self) -> None:
        self.assertIn("CH340", detect_chipset_from_hwid("USB VID:PID=1A86:7523"))
        self.assertIn("CP210", detect_chipset_from_hwid("USB VID:PID=10C4:EA60"))
        self.assertIn("FTDI", detect_chipset_from_hwid("USB VID:PID=0403:6001"))
        self.assertIn("PL2303", detect_chipset_from_hwid("USB VID:PID=067B:2303"))

        rule = generate_udev_rule("18d1", "4ee7")
        self.assertIn('ATTR{idVendor}=="18d1"', rule)
        with self.assertRaises(ValueError):
            generate_udev_rule("18", "4ee7")

        self.assertIsInstance(list_usb_descriptors(), list)
        pt = read_power_and_thermals()
        self.assertIn("thermals", pt)
        checks = run_system_self_test()
        self.assertTrue(any(c.name == "lsblk" and c.status == "OK" for c in checks))

        rc, out = run_script("echo ANDROFUS_SCRIPT_OK")
        self.assertEqual(rc, 0)
        self.assertEqual(out.strip(), "ANDROFUS_SCRIPT_OK")

        # TaskQueueManager
        qm = TaskQueueManager(max_workers=2)
        try:
            tid = qm.submit("Demo Job", lambda cb: cb(100.0, "Done", 0.0) or "ok")
            qm._pool.shutdown(wait=True)
            tasks = qm.list_tasks()
            self.assertEqual(tasks[0].id, tid)
            self.assertEqual(tasks[0].status, "DONE")
        finally:
            qm.shutdown()

        # Reports Lab (json/csv/txt/pdf)
        with tempfile.TemporaryDirectory() as tmp:
            cfg_home = os.path.join(tmp, "cfg")
            with patch.dict(os.environ, {"XDG_CONFIG_HOME": cfg_home}, clear=False):
                rep = collect_full_system_report()
                for ext in ("json", "csv", "txt", "pdf"):
                    out_f = os.path.join(tmp, f"rep.{ext}")
                    export_report(rep, out_f, fmt=ext)
                    self.assertTrue(os.path.isfile(out_f))
                with open(os.path.join(tmp, "rep.pdf"), "rb") as fh:
                    raw_pdf = fh.read()
                self.assertTrue(raw_pdf.startswith(b"%PDF-1.4"))
                self.assertIn(b"%%EOF", raw_pdf)

    def test_all_helper_subcommands_dry_run_and_safety(self) -> None:
        with tempfile.NamedTemporaryFile(suffix=".iso", delete=False) as tf:
            tf.write(b"\x00" * 4096)
            dummy_iso = tf.name
        try:
            commands = [
                ["flash-multi", "--iso", dummy_iso, "--devices", "/dev/sdX", "/dev/sdY", "--dry-run"],
                ["linux-persistence", "--device", "/dev/sdX", "--size-mb", "512", "--dry-run"],
                ["multiboot-update", "--device", "/dev/sdX", "--dry-run"],
                ["multiboot-ventoy", "--device", "/dev/sdX", "--dry-run"],
                ["format", "--device", "/dev/sdX", "--fs", "btrfs", "--cluster", "32K", "--dry-run"],
                ["partition-table", "--device", "/dev/sdX", "--scheme", "gpt", "--dry-run"],
                ["partition-add", "--device", "/dev/sdX", "--fs", "fat32", "--dry-run"],
                ["partition-delete", "--device", "/dev/sdX", "--number", "1", "--dry-run"],
                ["partition-resize", "--device", "/dev/sdX", "--number", "1", "--new-end", "50%", "--dry-run"],
                ["partition-label", "--device", "/dev/sdX", "--number", "1", "--label", "USB", "--dry-run"],
                ["partition-uuid", "--device", "/dev/sdX", "--number", "1", "--dry-run"],
                ["partition-flag", "--device", "/dev/sdX", "--number", "1", "--flag", "boot", "--dry-run"],
                ["partition-convert", "--device", "/dev/sdX", "--target", "gpt", "--dry-run"],
                ["partition-copy", "--src-device", "/dev/sdX", "--src-num", "1", "--dst-device", "/dev/sdY", "--dst-num", "1", "--dry-run"],
                ["clone-usb-to-usb", "--src", "/dev/sdX", "--dst", "/dev/sdY", "--dry-run"],
                ["clone-rescue", "--src", "/dev/sdX", "--dst", "/tmp/r.img", "--map", "/tmp/r.map", "--dry-run"],
                ["backup-ptable", "--device", "/dev/sdX", "--output", "/tmp/pt.sfdisk", "--dry-run"],
                ["restore-ptable", "--device", "/dev/sdX", "--input", dummy_iso, "--dry-run"],
                ["repair-fs", "--device", "/dev/sdX", "--number", "1", "--dry-run"],
                ["repair-gpt", "--device", "/dev/sdX", "--dry-run"],
                ["repair-mbr", "--device", "/dev/sdX", "--dry-run"],
                ["secure-wipe", "--device", "/dev/sdX", "--mode", "trim", "--dry-run"],
                ["read-sector", "--device", "/dev/sdX", "--lba", "0", "--dry-run"],
                ["mount-ro", "--source", dummy_iso, "--mountpoint", "/mnt/androfus_ro", "--loop", "--dry-run"],
                ["unmount-path", "--mountpoint", "/mnt/androfus_ro", "--dry-run"],
                ["luks-format", "--device", "/dev/sdX", "--number", "1", "--passphrase", "testpass", "--dry-run"],
                ["luks-open", "--device", "/dev/sdX", "--number", "1", "--passphrase", "testpass", "--dry-run"],
                ["luks-close", "--mapper", "androfus_vol", "--dry-run"],
            ]
            for cmd in commands:
                out_buf = io.StringIO()
                err_buf = io.StringIO()
                with redirect_stdout(out_buf), redirect_stderr(err_buf):
                    rc = helper_main(cmd)
                self.assertEqual(rc, 0, msg=f"Failed dry-run {cmd}: {out_buf.getvalue()} {err_buf.getvalue()}")
                last = json.loads(out_buf.getvalue().splitlines()[-1])
                self.assertTrue(last["ok"], msg=f"Unexpected helper failure for {cmd}: {last}")

            out_buf = io.StringIO()
            err_buf = io.StringIO()
            with redirect_stdout(out_buf), redirect_stderr(err_buf):
                rc_bad = helper_main(["secure-wipe", "--device", "/etc/passwd", "--mode", "zero"])
            self.assertEqual(rc_bad, 2)
        finally:
            if os.path.exists(dummy_iso):
                os.remove(dummy_iso)


if __name__ == "__main__":
    unittest.main()
