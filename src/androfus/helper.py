"""Privileged CLI helper (`androfus-helper`) invoked via Polkit (`pkexec`)."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from androfus import __version__
from androfus.core.backup_lab import (
    backup_partition_table,
    clone_usb_to_usb,
    clone_with_error_recovery,
    restore_partition_table,
)
from androfus.core.disk_lab import (
    SUPPORTED_FILESYSTEMS,
    clone_usb_to_image,
    format_usb_disk,
    scan_bad_sectors,
    secure_wipe_usb,
)
from androfus.core.disks import UnsafeDeviceError, validate_target_device
from androfus.core.flasher import (
    create_linux_persistence_partition,
    flash_multi_usb,
    flash_raw_iso,
    flash_windows_iso,
)
from androfus.core.image_tools import mount_read_only, unmount_path
from androfus.core.luks_lab import luks_close_volume, luks_format_partition, luks_open_partition
from androfus.core.multiboot import (
    create_multiboot_usb,
    install_ventoy_multiboot,
    update_multiboot_bootloader,
)
from androfus.core.partition_lab import (
    add_partition,
    convert_partition_table,
    copy_partition_block,
    create_partition_table,
    delete_partition,
    resize_partition,
    set_partition_flag,
    set_partition_label,
    set_partition_uuid,
)
from androfus.core.recovery_lab import repair_filesystem, repair_gpt_table, repair_mbr_signature
from androfus.core.sector_lab import read_file_or_device_sectors


def _emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False), flush=True)


def _progress(percent: float, message: str, speed_mb_s: float) -> None:
    _emit({
        "type": "progress",
        "percent": round(max(0.0, min(100.0, percent)), 2),
        "message": message,
        "speed_mb_s": round(speed_mb_s, 2),
    })


def build_parser() -> argparse.ArgumentParser:
    fs_choices = [f["id"] for f in SUPPORTED_FILESYSTEMS]
    parser = argparse.ArgumentParser(
        prog="androfus-helper",
        description="Androfus privileged USB operations helper (Polkit backend).",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    # 1. Flashing
    p_raw = sub.add_parser("flash-raw", help="Write ISO/IMG/compressed image to USB (DD mode)")
    p_raw.add_argument("--iso", required=True)
    p_raw.add_argument("--device", required=True)
    p_raw.add_argument("--verify", action="store_true")
    p_raw.add_argument("--dry-run", action="store_true")

    p_multi = sub.add_parser("flash-multi", help="Simultaneously write ISO/IMG to multiple USBs")
    p_multi.add_argument("--iso", required=True)
    p_multi.add_argument("--devices", nargs="+", required=True)
    p_multi.add_argument("--verify", action="store_true")
    p_multi.add_argument("--dry-run", action="store_true")

    p_pers = sub.add_parser("linux-persistence", help="Create Linux Live persistence partition")
    p_pers.add_argument("--device", required=True)
    p_pers.add_argument("--label", default="persistence")
    p_pers.add_argument("--size-mb", type=int, default=0)
    p_pers.add_argument("--dry-run", action="store_true")

    p_win = sub.add_parser("flash-windows", help="Create Windows 10/11 bootable USB")
    p_win.add_argument("--iso", required=True)
    p_win.add_argument("--device", required=True)
    p_win.add_argument("--scheme", choices=["gpt", "mbr"], default="gpt")
    p_win.add_argument("--label", default="ANDROFUS_WIN")
    p_win.add_argument("--no-bypass", action="store_true")
    p_win.add_argument("--dry-run", action="store_true")

    # 2. MultiBoot
    p_mb = sub.add_parser("create-multiboot", help="Initialize MultiBoot USB (GRUB2 UEFI+BIOS)")
    p_mb.add_argument("--device", required=True)
    p_mb.add_argument("--fs", choices=["exfat", "fat32", "ntfs", "ext4"], default="exfat")
    p_mb.add_argument("--label", default="ANDROFUS_ISO")
    p_mb.add_argument("--menu-title", default="Androfus MultiBoot Studio")
    p_mb.add_argument("--timeout", type=int, default=15)
    p_mb.add_argument("--dry-run", action="store_true")

    p_mbu = sub.add_parser("multiboot-update", help="Update GRUB2 & menu on MultiBoot USB")
    p_mbu.add_argument("--device", required=True)
    p_mbu.add_argument("--menu-title", default="Androfus MultiBoot Studio")
    p_mbu.add_argument("--timeout", type=int, default=15)
    p_mbu.add_argument("--label", default="ANDROFUS_ISO")
    p_mbu.add_argument("--dry-run", action="store_true")

    p_vent = sub.add_parser("multiboot-ventoy", help="Install Ventoy MultiBoot if installed")
    p_vent.add_argument("--device", required=True)
    p_vent.add_argument("--dry-run", action="store_true")

    # 3 & 4. Formatting & Partitions
    p_fmt = sub.add_parser("format", help="Format a USB drive (12 filesystems)")
    p_fmt.add_argument("--device", required=True)
    p_fmt.add_argument("--fs", choices=fs_choices, default="exfat")
    p_fmt.add_argument("--scheme", choices=["gpt", "mbr"], default="gpt")
    p_fmt.add_argument("--label", default="ANDROFUS")
    p_fmt.add_argument("--cluster", default="auto")
    p_fmt.add_argument("--full-wipe", action="store_true")
    p_fmt.add_argument("--dry-run", action="store_true")

    p_pt = sub.add_parser("partition-table", help="Create GPT or MBR partition table on USB")
    p_pt.add_argument("--device", required=True)
    p_pt.add_argument("--scheme", choices=["gpt", "mbr"], default="gpt")
    p_pt.add_argument("--dry-run", action="store_true")

    p_pa = sub.add_parser("partition-add", help="Add primary partition on USB")
    p_pa.add_argument("--device", required=True)
    p_pa.add_argument("--fs", choices=fs_choices, default="fat32")
    p_pa.add_argument("--start", default="1MiB")
    p_pa.add_argument("--end", default="100%")
    p_pa.add_argument("--align", default="optimal")
    p_pa.add_argument("--dry-run", action="store_true")

    p_pd = sub.add_parser("partition-delete", help="Delete partition number on USB")
    p_pd.add_argument("--device", required=True)
    p_pd.add_argument("--number", type=int, required=True)
    p_pd.add_argument("--dry-run", action="store_true")

    p_pr = sub.add_parser("partition-resize", help="Resize partition on USB")
    p_pr.add_argument("--device", required=True)
    p_pr.add_argument("--number", type=int, required=True)
    p_pr.add_argument("--new-end", required=True)
    p_pr.add_argument("--dry-run", action="store_true")

    p_pl = sub.add_parser("partition-label", help="Change partition label")
    p_pl.add_argument("--device", required=True)
    p_pl.add_argument("--number", type=int, required=True)
    p_pl.add_argument("--label", required=True)
    p_pl.add_argument("--dry-run", action="store_true")

    p_pu = sub.add_parser("partition-uuid", help="Change partition UUID")
    p_pu.add_argument("--device", required=True)
    p_pu.add_argument("--number", type=int, required=True)
    p_pu.add_argument("--uuid", default="")
    p_pu.add_argument("--dry-run", action="store_true")

    p_pf = sub.add_parser("partition-flag", help="Set/unset partition flag")
    p_pf.add_argument("--device", required=True)
    p_pf.add_argument("--number", type=int, required=True)
    p_pf.add_argument("--flag", required=True)
    p_pf.add_argument("--off", action="store_true")
    p_pf.add_argument("--dry-run", action="store_true")

    p_pc = sub.add_parser("partition-convert", help="Convert GPT <-> MBR")
    p_pc.add_argument("--device", required=True)
    p_pc.add_argument("--target", choices=["gpt", "mbr"], required=True)
    p_pc.add_argument("--dry-run", action="store_true")

    p_pcp = sub.add_parser("partition-copy", help="Copy partition block-by-block")
    p_pcp.add_argument("--src-device", required=True)
    p_pcp.add_argument("--src-num", type=int, required=True)
    p_pcp.add_argument("--dst-device", required=True)
    p_pcp.add_argument("--dst-num", type=int, required=True)
    p_pcp.add_argument("--dry-run", action="store_true")

    # 5, 7, 8, 11 & 12. Scan, Wipe, Clone, Backup, Repair, LUKS, Mount, Sector
    p_scan = sub.add_parser("scan-badblocks", help="Read-only bad-sector scan")
    p_scan.add_argument("--device", required=True)
    p_scan.add_argument("--max-mb", type=int, default=0)
    p_scan.add_argument("--dry-run", action="store_true")

    p_clone = sub.add_parser("clone-to-img", help="Clone USB 1:1 to a .img file")
    p_clone.add_argument("--device", required=True)
    p_clone.add_argument("--output", required=True)
    p_clone.add_argument("--dry-run", action="store_true")

    p_u2u = sub.add_parser("clone-usb-to-usb", help="Clone one USB directly to another USB")
    p_u2u.add_argument("--src", required=True)
    p_u2u.add_argument("--dst", required=True)
    p_u2u.add_argument("--verify", action="store_true")
    p_u2u.add_argument("--dry-run", action="store_true")

    p_resc = sub.add_parser("clone-rescue", help="Fault-tolerant resumable clone with .map")
    p_resc.add_argument("--src", required=True)
    p_resc.add_argument("--dst", required=True)
    p_resc.add_argument("--map", required=True)
    p_resc.add_argument("--dry-run", action="store_true")

    p_bpt = sub.add_parser("backup-ptable", help="Backup partition table via sfdisk -d")
    p_bpt.add_argument("--device", required=True)
    p_bpt.add_argument("--output", required=True)
    p_bpt.add_argument("--dry-run", action="store_true")

    p_rpt = sub.add_parser("restore-ptable", help="Restore partition table via sfdisk")
    p_rpt.add_argument("--device", required=True)
    p_rpt.add_argument("--input", required=True)
    p_rpt.add_argument("--dry-run", action="store_true")

    p_rfs = sub.add_parser("repair-fs", help="Repair USB partition filesystem")
    p_rfs.add_argument("--device", required=True)
    p_rfs.add_argument("--number", type=int, default=1)
    p_rfs.add_argument("--dry-run", action="store_true")

    p_rgpt = sub.add_parser("repair-gpt", help="Repair GPT backup header")
    p_rgpt.add_argument("--device", required=True)
    p_rgpt.add_argument("--dry-run", action="store_true")

    p_rmbr = sub.add_parser("repair-mbr", help="Repair MBR 0x55AA boot signature")
    p_rmbr.add_argument("--device", required=True)
    p_rmbr.add_argument("--dry-run", action="store_true")

    p_wipe = sub.add_parser("secure-wipe", help="Securely overwrite/TRIM a removable USB drive")
    p_wipe.add_argument("--device", required=True)
    p_wipe.add_argument("--mode", choices=["zero", "random", "dod3", "trim"], default="zero")
    p_wipe.add_argument("--dry-run", action="store_true")

    p_sec = sub.add_parser("read-sector", help="Read raw sectors from a removable USB drive")
    p_sec.add_argument("--device", required=True)
    p_sec.add_argument("--lba", type=int, default=0)
    p_sec.add_argument("--count", type=int, default=1)
    p_sec.add_argument("--dry-run", action="store_true")

    p_mnt = sub.add_parser("mount-ro", help="Mount ISO/IMG or USB partition read-only")
    p_mnt.add_argument("--source", required=True)
    p_mnt.add_argument("--mountpoint", required=True)
    p_mnt.add_argument("--loop", action="store_true")
    p_mnt.add_argument("--dry-run", action="store_true")

    p_umnt = sub.add_parser("unmount-path", help="Unmount a mountpoint")
    p_umnt.add_argument("--mountpoint", required=True)
    p_umnt.add_argument("--dry-run", action="store_true")

    p_lf = sub.add_parser("luks-format", help="Encrypt USB partition with LUKS2")
    p_lf.add_argument("--device", required=True)
    p_lf.add_argument("--number", type=int, default=1)
    p_lf.add_argument("--fs", choices=["ext4", "exfat", "fat32"], default="ext4")
    p_lf.add_argument("--label", default="ANDROFUS_LUKS")
    p_lf.add_argument("--passphrase", required=True)
    p_lf.add_argument("--dry-run", action="store_true")

    p_lo = sub.add_parser("luks-open", help="Unlock LUKS2 USB partition")
    p_lo.add_argument("--device", required=True)
    p_lo.add_argument("--number", type=int, default=1)
    p_lo.add_argument("--mapper", default="androfus_vol")
    p_lo.add_argument("--passphrase", required=True)
    p_lo.add_argument("--dry-run", action="store_true")

    p_lc = sub.add_parser("luks-close", help="Lock LUKS2 mapped volume")
    p_lc.add_argument("--mapper", default="androfus_vol")
    p_lc.add_argument("--dry-run", action="store_true")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        c = args.command
        if c == "flash-raw":
            res = flash_raw_iso(args.iso, args.device, verify=args.verify, progress_cb=_progress, dry_run=args.dry_run)
        elif c == "flash-multi":
            res = flash_multi_usb(args.iso, args.devices, verify=args.verify, progress_cb=_progress, dry_run=args.dry_run)
        elif c == "linux-persistence":
            res = create_linux_persistence_partition(args.device, label=args.label, size_mb=args.size_mb, dry_run=args.dry_run)
        elif c == "flash-windows":
            res = flash_windows_iso(args.iso, args.device, scheme=args.scheme, label=args.label, win11_bypass=not args.no_bypass, progress_cb=_progress, dry_run=args.dry_run)
        elif c == "create-multiboot":
            res = create_multiboot_usb(args.device, data_fs=args.fs, label=args.label, menu_title=args.menu_title, timeout=args.timeout, progress_cb=_progress, dry_run=args.dry_run)
        elif c == "multiboot-update":
            res = update_multiboot_bootloader(args.device, menu_title=args.menu_title, timeout=args.timeout, label=args.label, dry_run=args.dry_run)
        elif c == "multiboot-ventoy":
            res = install_ventoy_multiboot(args.device, dry_run=args.dry_run)
        elif c == "format":
            res = format_usb_disk(args.device, filesystem=args.fs, scheme=args.scheme, label=args.label, quick=not args.full_wipe, progress_cb=_progress, dry_run=args.dry_run, cluster_size=args.cluster)
        elif c == "partition-table":
            res = create_partition_table(args.device, scheme=args.scheme, dry_run=args.dry_run)
        elif c == "partition-add":
            res = add_partition(args.device, fs=args.fs, start=args.start, end=args.end, align=args.align, dry_run=args.dry_run)
        elif c == "partition-delete":
            res = delete_partition(args.device, number=args.number, dry_run=args.dry_run)
        elif c == "partition-resize":
            res = resize_partition(args.device, number=args.number, new_end=args.new_end, dry_run=args.dry_run)
        elif c == "partition-label":
            res = set_partition_label(args.device, number=args.number, new_label=args.label, dry_run=args.dry_run)
        elif c == "partition-uuid":
            res = set_partition_uuid(args.device, number=args.number, new_uuid=args.uuid, dry_run=args.dry_run)
        elif c == "partition-flag":
            res = set_partition_flag(args.device, number=args.number, flag=args.flag, state=not args.off, dry_run=args.dry_run)
        elif c == "partition-convert":
            res = convert_partition_table(args.device, target_scheme=args.target, dry_run=args.dry_run)
        elif c == "partition-copy":
            res = copy_partition_block(args.src_device, args.src_num, args.dst_device, args.dst_num, progress_cb=_progress, dry_run=args.dry_run)
        elif c == "scan-badblocks":
            res = scan_bad_sectors(args.device, max_mb=args.max_mb, progress_cb=_progress, dry_run=args.dry_run)
        elif c == "clone-to-img":
            res = clone_usb_to_image(args.device, args.output, progress_cb=_progress, dry_run=args.dry_run)
        elif c == "clone-usb-to-usb":
            res = clone_usb_to_usb(args.src, args.dst, verify=args.verify, progress_cb=_progress, dry_run=args.dry_run)
        elif c == "clone-rescue":
            res = clone_with_error_recovery(args.src, args.dst, args.map, progress_cb=_progress, dry_run=args.dry_run)
        elif c == "backup-ptable":
            res = backup_partition_table(args.device, args.output, dry_run=args.dry_run)
        elif c == "restore-ptable":
            res = restore_partition_table(args.device, args.input, dry_run=args.dry_run)
        elif c == "repair-fs":
            res = repair_filesystem(args.device, part_num=args.number, dry_run=args.dry_run)
        elif c == "repair-gpt":
            res = repair_gpt_table(args.device, dry_run=args.dry_run)
        elif c == "repair-mbr":
            res = repair_mbr_signature(args.device, dry_run=args.dry_run)
        elif c == "secure-wipe":
            res = secure_wipe_usb(args.device, mode=args.mode, progress_cb=_progress, dry_run=args.dry_run)
        elif c == "read-sector":
            if args.dry_run:
                res = {"dry_run": True, "lba": args.lba, "count": args.count, "hex_dump": "00000000  [DRY-RUN]", "signatures": ["DRY-RUN"]}
            else:
                validate_target_device(args.device)
                sec = read_file_or_device_sectors(args.device, lba=args.lba, count=args.count)
                res = {"dry_run": False, "lba": sec.lba, "offset_bytes": sec.offset_bytes, "hex_dump": sec.hex_dump, "signatures": list(sec.signatures)}
        elif c == "mount-ro":
            res = mount_read_only(args.source, args.mountpoint, loop=args.loop, dry_run=args.dry_run)
        elif c == "unmount-path":
            res = unmount_path(args.mountpoint, dry_run=args.dry_run)
        elif c == "luks-format":
            res = luks_format_partition(args.device, args.passphrase, part_num=args.number, fs=args.fs, label=args.label, dry_run=args.dry_run)
        elif c == "luks-open":
            res = luks_open_partition(args.device, args.number, args.mapper, args.passphrase, dry_run=args.dry_run)
        elif c == "luks-close":
            res = luks_close_volume(args.mapper, dry_run=args.dry_run)
        else:
            raise ValueError(f"Comando desconocido: {c}")

        _emit({"type": "result", "ok": True, "data": res})
        return 0
    except UnsafeDeviceError as exc:
        _emit({"type": "result", "ok": False, "error": str(exc)})
        print(str(exc), file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001
        _emit({"type": "result", "ok": False, "error": str(exc)})
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
