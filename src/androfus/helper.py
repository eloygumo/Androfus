"""Privileged CLI helper (`androfus-helper`) invoked via Polkit (`pkexec`)."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from androfus import __version__
from androfus.core.disk_lab import clone_usb_to_image, format_usb_disk, scan_bad_sectors
from androfus.core.disks import UnsafeDeviceError
from androfus.core.flasher import flash_raw_iso, flash_windows_iso
from androfus.core.multiboot import create_multiboot_usb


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
    parser = argparse.ArgumentParser(
        prog="androfus-helper",
        description="Androfus privileged disk operations helper (Polkit backend).",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_raw = sub.add_parser("flash-raw", help="Write ISO/IMG directly to USB (DD mode)")
    p_raw.add_argument("--iso", required=True)
    p_raw.add_argument("--device", required=True)
    p_raw.add_argument("--verify", action="store_true")
    p_raw.add_argument("--dry-run", action="store_true")

    p_win = sub.add_parser("flash-windows", help="Create Windows 10/11 bootable USB")
    p_win.add_argument("--iso", required=True)
    p_win.add_argument("--device", required=True)
    p_win.add_argument("--scheme", choices=["gpt", "mbr"], default="gpt")
    p_win.add_argument("--label", default="ANDROFUS_WIN")
    p_win.add_argument("--no-bypass", action="store_true")
    p_win.add_argument("--dry-run", action="store_true")

    p_mb = sub.add_parser("create-multiboot", help="Initialize Androy MultiBoot USB (GRUB2 UEFI+BIOS)")
    p_mb.add_argument("--device", required=True)
    p_mb.add_argument("--fs", choices=["exfat", "fat32", "ntfs", "ext4"], default="exfat")
    p_mb.add_argument("--label", default="ANDROFUS_ISO")
    p_mb.add_argument("--dry-run", action="store_true")

    p_fmt = sub.add_parser("format", help="Format a USB drive")
    p_fmt.add_argument("--device", required=True)
    p_fmt.add_argument("--fs", choices=["fat32", "exfat", "ntfs", "ext4"], default="exfat")
    p_fmt.add_argument("--scheme", choices=["gpt", "mbr"], default="gpt")
    p_fmt.add_argument("--label", default="ANDROFUS")
    p_fmt.add_argument("--full-wipe", action="store_true")
    p_fmt.add_argument("--dry-run", action="store_true")

    p_scan = sub.add_parser("scan-badblocks", help="Read-only bad-sector scan")
    p_scan.add_argument("--device", required=True)
    p_scan.add_argument("--max-mb", type=int, default=0)
    p_scan.add_argument("--dry-run", action="store_true")

    p_clone = sub.add_parser("clone-to-img", help="Clone USB 1:1 to a .img file")
    p_clone.add_argument("--device", required=True)
    p_clone.add_argument("--output", required=True)
    p_clone.add_argument("--dry-run", action="store_true")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "flash-raw":
            res = flash_raw_iso(
                iso_path=args.iso,
                device_path=args.device,
                verify=args.verify,
                progress_cb=_progress,
                dry_run=args.dry_run,
            )
        elif args.command == "flash-windows":
            res = flash_windows_iso(
                iso_path=args.iso,
                device_path=args.device,
                scheme=args.scheme,
                label=args.label,
                win11_bypass=not args.no_bypass,
                progress_cb=_progress,
                dry_run=args.dry_run,
            )
        elif args.command == "create-multiboot":
            res = create_multiboot_usb(
                device_path=args.device,
                data_fs=args.fs,
                label=args.label,
                progress_cb=_progress,
                dry_run=args.dry_run,
            )
        elif args.command == "format":
            res = format_usb_disk(
                device_path=args.device,
                filesystem=args.fs,
                scheme=args.scheme,
                label=args.label,
                quick=not args.full_wipe,
                progress_cb=_progress,
                dry_run=args.dry_run,
            )
        elif args.command == "scan-badblocks":
            res = scan_bad_sectors(
                device_path=args.device,
                max_mb=args.max_mb,
                progress_cb=_progress,
                dry_run=args.dry_run,
            )
        elif args.command == "clone-to-img":
            res = clone_usb_to_image(
                device_path=args.device,
                output_img=args.output,
                progress_cb=_progress,
                dry_run=args.dry_run,
            )
        else:
            raise ValueError(f"Comando desconocido: {args.command}")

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
