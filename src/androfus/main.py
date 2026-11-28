"""Entrypoint for Androfus (GTK4/Libadwaita GUI + quick CLI diagnostics)."""

from __future__ import annotations

import argparse
import json
import sys

from androfus import APP_NAME, __version__
from androfus.core.disks import format_bytes, list_usb_disks
from androfus.core.iso import compute_checksum, inspect_image


def build_cli_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="androfus",
        description=f"{APP_NAME} {__version__} — Bootable USB, MultiBoot, Disk Lab & UART/ADB Toolkit",
    )
    parser.add_argument("--version", action="version", version=f"androfus {__version__}")
    parser.add_argument("--list-usb", action="store_true", help="List detected safe removable USB drives")
    parser.add_argument("--inspect", metavar="ISO", help="Inspect an ISO/IMG file and print JSON metadata")
    parser.add_argument("--hash", metavar="FILE", help="Compute SHA-256 hash of a file")
    return parser


def main(argv: list[str] | None = None) -> int:
    args_list = sys.argv[1:] if argv is None else argv
    parser = build_cli_parser()
    args, remaining = parser.parse_known_args(args_list)

    if args.list_usb:
        devices = list_usb_disks()
        if not devices:
            print("No se detectaron unidades USB extraíbles.")
            return 0
        for dev in devices:
            print(f"{dev.path}\t{format_bytes(dev.size_bytes)}\t{dev.transport}\t{dev.vendor} {dev.model}".strip())
        return 0

    if args.inspect:
        info = inspect_image(args.inspect)
        print(json.dumps(info.__dict__, indent=2, ensure_ascii=False))
        return 0

    if args.hash:
        digest = compute_checksum(args.hash, "sha256")
        print(f"{digest}  {args.hash}")
        return 0

    from androfus.ui.window import run_gui

    return run_gui([sys.argv[0], *remaining])


if __name__ == "__main__":
    raise SystemExit(main())
