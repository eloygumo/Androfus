"""Entrypoint for Androfus (GTK4/Libadwaita GUI, interactive terminal menu & CLI)."""

from __future__ import annotations

import argparse
import json
import os
import sys

from androfus import APP_NAME, __version__
from androfus.cli_ui import (
    render_full_help,
    render_welcome_banner,
    run_interactive_menu,
)
from androfus.core.disks import format_bytes, list_usb_disks
from androfus.core.iso import compute_checksum, inspect_image


def build_cli_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="androfus",
        add_help=False,
        description=f"{APP_NAME} {__version__} — Bootable USB, MultiBoot, Disk Lab & UART/ADB Toolkit",
    )
    parser.add_argument("-h", "--help", action="store_true", help="Show full Androfus help and exit")
    parser.add_argument("-m", "--menu", action="store_true", help="Open full-screen cfdisk-style terminal UI")
    parser.add_argument("--plain-menu", action="store_true", help="Force line-based terminal menu")
    parser.add_argument("--welcome", action="store_true", help="Show green welcome banner and exit")
    parser.add_argument("--version", action="version", version=f"androfus {__version__}")
    parser.add_argument("--list-usb", action="store_true", help="List detected safe removable USB drives")
    parser.add_argument("--inspect", metavar="ISO", help="Inspect an ISO/IMG file and print JSON metadata")
    parser.add_argument("--hash", metavar="FILE", help="Compute SHA-256 hash of a file")
    return parser


def _launch_terminal_menu(plain: bool = False) -> int:
    if (
        not plain
        and sys.stdin.isatty()
        and sys.stdout.isatty()
        and os.environ.get("TERM", "") not in {"", "dumb"}
    ):
        from androfus.tui import run_fullscreen_tui

        return run_fullscreen_tui()
    return run_interactive_menu()


def main(argv: list[str] | None = None) -> int:
    args_list = sys.argv[1:] if argv is None else argv
    parser = build_cli_parser()
    args, remaining = parser.parse_known_args(args_list)

    subcmd = remaining[0].lower() if remaining else None

    if args.help or subcmd == "help":
        print(render_full_help())
        return 0

    if args.welcome or subcmd == "welcome":
        print(render_welcome_banner())
        return 0

    if args.menu or args.plain_menu or subcmd == "menu":
        return _launch_terminal_menu(plain=args.plain_menu)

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

    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return _launch_terminal_menu(plain=False)

    from androfus.ui.window import run_gui

    return run_gui([sys.argv[0], *remaining])


if __name__ == "__main__":
    raise SystemExit(main())
