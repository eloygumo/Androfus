"""Entrypoint for Androfus (GTK4/Libadwaita GUI, full-screen TUI & CLI automation)."""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys

from androfus import __version__
from androfus.cli_ui import (
    render_full_help,
    render_welcome_banner,
    run_interactive_menu,
)
from androfus.core.config import get_app_name, set_app_name, set_language_setting
from androfus.core.disks import format_bytes, list_usb_disks
from androfus.core.i18n import get_active_language, tr as _
from androfus.core.iso import compute_checksum, inspect_image
from androfus.core.kernel_lab import run_system_self_test
from androfus.core.reports_lab import collect_full_system_report, export_report
from androfus.core.sector_lab import compare_binary_images
from androfus.core.vault_lab import decrypt_from_vault, encrypt_to_vault


def build_cli_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="androfus",
        add_help=False,
        description=f"{get_app_name()} {__version__} — 15-Module Linux USB Engineering Suite",
    )
    parser.add_argument("-h", "--help", action="store_true", help="Show full Androfus help and exit")
    parser.add_argument("-m", "--menu", action="store_true", help="Open full-screen cfdisk-style terminal UI")
    parser.add_argument("--plain-menu", action="store_true", help="Force line-based terminal menu")
    parser.add_argument("--welcome", action="store_true", help="Show green welcome banner and exit")
    parser.add_argument("--version", action="version", version=f"androfus {__version__}")
    parser.add_argument("--list-usb", action="store_true", help="List detected safe removable USB drives")
    parser.add_argument("--inspect", metavar="ISO", help="Inspect an ISO/IMG file and print JSON metadata")
    parser.add_argument("--hash", metavar="FILE", help="Compute MD5/SHA-256/SHA-512 hashes of a file")
    parser.add_argument("--compare", nargs=2, metavar=("FILE_A", "FILE_B"), help="Compare two binary images byte-by-byte")
    parser.add_argument("--report", metavar="OUT_FILE", help="Export 1-click report (json/csv/txt/pdf)")
    parser.add_argument("--self-test", action="store_true", help="Run USB system dependency self-test")
    parser.add_argument("--set-name", metavar="NAME", help="Customize application display name")
    parser.add_argument(
        "--lang",
        choices=["auto", "en", "es"],
        help="Set interface language (auto = system locale with English default)",
    )
    parser.add_argument("--vault-encrypt", nargs=2, metavar=("SRC", "DST_AVLT"), help="Encrypt with AndroVault Ultra")
    parser.add_argument("--vault-decrypt", nargs=2, metavar=("SRC_AVLT", "OUT_DIR"), help="Decrypt AndroVault .avlt")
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

    if args.lang:
        saved_lang = set_language_setting(args.lang)
        has_action = any([
            args.help, args.welcome, args.menu, args.plain_menu, args.list_usb,
            args.inspect, args.hash, args.compare, args.report, args.self_test,
            args.set_name, args.vault_encrypt, args.vault_decrypt,
            subcmd in {"help", "welcome", "menu"},
        ])
        if not has_action:
            print(_("Language updated to: {mode} (active: {active})", mode=saved_lang, active=get_active_language()))
            return 0

    if args.help or subcmd == "help":
        print(render_full_help())
        return 0

    if args.welcome or subcmd == "welcome":
        print(render_welcome_banner())
        return 0

    if args.set_name:
        saved = set_app_name(args.set_name)
        print(_("Application name updated to: {name}", name=saved))
        return 0

    if args.menu or args.plain_menu or subcmd == "menu":
        return _launch_terminal_menu(plain=args.plain_menu)

    if args.list_usb:
        devices = list_usb_disks()
        if not devices:
            print(_("No removable USB drives detected."))
            return 0
        for dev in devices:
            print(f"{dev.path}\t{format_bytes(dev.size_bytes)}\t{dev.transport}\t{dev.vendor} {dev.model}".strip())
        return 0

    if args.inspect:
        info = inspect_image(args.inspect)
        print(json.dumps(info.__dict__, indent=2, ensure_ascii=False))
        return 0

    if args.hash:
        print(json.dumps({
            "file": args.hash,
            "md5": compute_checksum(args.hash, "md5"),
            "sha256": compute_checksum(args.hash, "sha256"),
            "sha512": compute_checksum(args.hash, "sha512"),
        }, indent=2, ensure_ascii=False))
        return 0

    if args.compare:
        res = compare_binary_images(args.compare[0], args.compare[1])
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0 if res.get("identical") else 1

    if args.report:
        rep = collect_full_system_report()
        written = export_report(rep, args.report)
        print(_("Report exported to: {path}", path=written))
        return 0

    if args.self_test:
        for c in run_system_self_test():
            print(f"[{c.status:<4}] {c.category:<12} {c.name:<18} {c.detail}")
        return 0

    if args.vault_encrypt:
        pwd = os.environ.get("ANDROFUS_VAULT_PASSWORD") or getpass.getpass(_("Vault Ultra Passphrase: "))
        info = encrypt_to_vault(args.vault_encrypt[0], args.vault_encrypt[1], pwd)
        print(json.dumps(info, indent=2, ensure_ascii=False))
        return 0

    if args.vault_decrypt:
        pwd = os.environ.get("ANDROFUS_VAULT_PASSWORD") or getpass.getpass(_("Vault Ultra Passphrase: "))
        info = decrypt_from_vault(args.vault_decrypt[0], args.vault_decrypt[1], pwd)
        print(json.dumps(info, indent=2, ensure_ascii=False))
        return 0

    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return _launch_terminal_menu(plain=False)

    from androfus.ui.window import run_gui

    return run_gui([sys.argv[0], *remaining])


if __name__ == "__main__":
    raise SystemExit(main())
