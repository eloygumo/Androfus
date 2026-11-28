"""Terminal UI: green pendrive welcome banner, full `androfus help` & categorized `--menu`."""

from __future__ import annotations

import os
import shlex
import sys
from typing import Callable, TextIO

from androfus import HOMEPAGE, __version__
from androfus.core.adb_lab import extract_apk, list_android_devices, list_installed_packages, run_adb_command, run_fastboot_command
from androfus.core.benchmark_lab import run_fake_capacity_test, run_usb_benchmark
from androfus.core.disk_lab import wipe_free_space
from androfus.core.disks import BlockDevice, format_bytes, list_usb_disks
from androfus.core.image_tools import list_active_mounts, shrink_and_compress_image
from androfus.core.iso import compute_checksum, inspect_image
from androfus.core.kernel_lab import (
    list_usb_descriptors,
    read_power_and_thermals,
    read_recent_kernel_usb_logs,
    run_system_self_test,
)
from androfus.core.multiboot import copy_iso_to_multiboot, generate_grub_cfg, list_multiboot_isos
from androfus.core.nfc_lab import decode_ndef_message, detect_nfc_environment, encode_ndef_text, encode_ndef_uri, scan_nfc_tag
from androfus.core.os_downloader import OS_CATALOG, download_iso
from androfus.core.partition_lab import inspect_disk_partitions
from androfus.core.privileged import run_privileged_helper
from androfus.core.script_lab import SCRIPT_PRESETS, run_script
from androfus.core.sector_lab import read_file_or_device_sectors
from androfus.core.security_lab import (
    apply_autorun_vaccine,
    check_autorun_vaccine,
    list_usb_hid_devices,
    quarantine_files,
    scan_usb_malware,
)
from androfus.core.serial_lab import list_serial_ports
from androfus.core.storage_tools import (
    analyze_storage,
    apply_batch_rename,
    clean_usb_junk,
    find_duplicates,
    preview_batch_rename,
    scan_usb_junk,
)
from androfus.core.vault_lab import decrypt_from_vault, encrypt_to_vault
from androfus.core.vm_lab import detect_vm_capabilities, launch_vm
from androfus.core.wifi_server import WifiUsbServer

GREEN = "\033[1;32m"
BRIGHT_GREEN = "\033[92m"
MINT = "\033[32m"
BOLD = "\033[1;97m"
DIM = "\033[2;37m"
AMBER = "\033[1;33m"
RED = "\033[1;31m"
RESET = "\033[0m"

USB_LOGO_LINES: tuple[str, ...] = (
    "   ▄████████▄   ",
    "   ██▀ ██ ▀██   ",
    "   ██████████   ",
    "▄██████████████▄",
    "████████▀███████",
    "███████▀ ███████",
    "█████▀   ▀▀▀████",
    "████       ▄████",
    "███████  ▄██████",
    "██████▀▄████████",
    "▀██████████████▀",
    "  ▀▀████████▀▀  ",
)


def use_color(color: bool | None = None) -> bool:
    if color is not None:
        return color
    return not os.environ.get("NO_COLOR")


def _c(code: str, text: str, enabled: bool) -> str:
    return f"{code}{text}{RESET}" if enabled else text


def render_welcome_banner(color: bool | None = None) -> str:
    """Return the emerald/green English welcome banner with USB pendrive logo."""
    enabled = use_color(color)
    info_lines = [
        "",
        _c(GREEN, f"ANDROFUS FOR LINUX  (v{__version__})", enabled),
        _c(MINT, "────────────────────────────────────────────────────", enabled),
        _c(GREEN, "Welcome to Androfus for Linux!", enabled),
        _c(BRIGHT_GREEN, "Open-source Bootable USB Creator, MultiBoot Studio,", enabled),
        _c(BRIGHT_GREEN, "Forensic Disk Lab, Security Vault & UART/ADB/NFC.", enabled),
        "",
        f"  {_c(GREEN, '•', enabled)} Launch Desktop GUI : {_c(BOLD, 'androfus', enabled)}",
        f"  {_c(GREEN, '•', enabled)} Interactive Menu   : {_c(BOLD, 'androfus --menu', enabled)}",
        f"  {_c(GREEN, '•', enabled)} Full Help Guide    : {_c(BOLD, 'androfus help', enabled)}",
        f"  {_c(GREEN, '•', enabled)} GitHub Repository  : {_c(MINT, HOMEPAGE, enabled)}",
        _c(DIM, "Protected by Polkit (pkexec) — OS disks stay safe.", enabled),
    ]
    lines = [
        f"  {_c(GREEN, logo_line, enabled)}    {info_line}"
        for logo_line, info_line in zip(USB_LOGO_LINES, info_lines)
    ]
    return "\n".join(lines)


def render_full_help(color: bool | None = None) -> str:
    """Return the full `androfus help` output listing all 6 suites and CLI commands."""
    enabled = use_color(color)
    banner = render_welcome_banner(color=enabled)

    def sec(title: str) -> str:
        return _c(GREEN, f"══ {title} {'═' * max(2, 60 - len(title))}", enabled)

    def cmd(name: str, desc: str) -> str:
        return f"  {_c(BRIGHT_GREEN, f'{name:<28}', enabled)} {desc}"

    body = [
        "",
        sec("COMMANDS"),
        cmd("androfus", "Open the GTK4 / Libadwaita GUI (auto-opens TUI if headless)"),
        cmd("androfus --menu  (-m, menu)", "Full-screen cfdisk-style terminal UI (all 23 tools)"),
        cmd("androfus --plain-menu", "Line-based interactive terminal menu (for pipes / dumb TERM)"),
        cmd("androfus help    (-h, --help)", "Show this complete help guide and exit"),
        cmd("androfus welcome (--welcome)", "Display the green USB logo welcome banner"),
        cmd("androfus --list-usb", "List detected safe removable USB drives"),
        cmd("androfus --inspect <ISO>", "Analyze an ISO/IMG file and print JSON metadata"),
        cmd("androfus --hash <FILE>", "Calculate the SHA-256 checksum of a file"),
        cmd("androfus --version", "Print the installed Androfus version"),
        "",
        sec("AVAILABLE MODULES (FULL LINUX SUITE)"),
        f"  {_c(BOLD, '1. Boot & Image Studio', enabled)}",
        "     - Raw DD Flasher (Linux/Rescue/.img + verify) & Windows 10/11 Builder (Split WIM + Bypass)",
        "     - Androy MultiBoot (GRUB2 UEFI+BIOS), Official OS Downloader, AndroBox VM (QEMU/KVM)",
        "     - Ghost Read-Only Mounter & Image Shrinker (zstd / xz / gzip / zero-trim)",
        f"  {_c(BOLD, '2. Disks, Partitions & Forensics', enabled)}",
        "     - Formatter (exFAT/FAT32/NTFS/ext4), Partition Manager (GPT/MBR), Hex Sector Viewer",
        "     - Bad-Sector Scanner, 1:1 IMG Cloner, Benchmark Pro, Fake-Capacity Tester, Secure Wiper",
        f"  {_c(BOLD, '3. Storage Utilities', enabled)}",
        "     - Storage Analyzer, SHA-256 Duplicate Finder, USB Junk Cleaner, Batch Renamer",
        f"  {_c(BOLD, '4. Security & Network', enabled)}",
        "     - AndroVault AES-256-GCM (.avlt), Autorun Vaccine, Malware Triage/Quarantine",
        "     - BadUSB Guard (HID/udev monitor) & Wi-Fi USB HTTP Server (LAN + optional PIN)",
        f"  {_c(BOLD, '5. Hardware, Kernel & Self-Test', enabled)}",
        "     - Serial UART Console, ADB/Fastboot + APK Extractor, USB Descriptors & History",
        "     - Kernel dmesg/udev Monitor, Power & Thermal Sensors, Auto-Triage Self-Test, Script Runner",
        f"  {_c(BOLD, '6. Linux NFC Lab', enabled)}",
        "     - USB Reader Detection (ACR122U/libnfc/PC-SC) + NDEF URI/Text Encoder & Decoder",
        "",
        sec("SAFETY & TIPS"),
        "  • Privileged disk writes run inside /usr/libexec/androfus-helper via Polkit (pkexec).",
        "  • System disks hosting /, /boot, /home, or internal SATA/NVMe are strictly blocked.",
        "  • For UART serial ports without sudo: sudo usermod -aG dialout $USER (then re-login).",
        f"  • Optional packs: {_c(DIM, 'sudo apt install wimtools grub-pc-bin grub-efi-amd64-bin qemu-system-x86 ovmf', enabled)}",
        f"  • GitHub & issues: {_c(MINT, HOMEPAGE, enabled)}",
    ]
    return banner + "\n" + "\n".join(body)


def render_progress_bar(
    percent: float,
    message: str,
    speed_mb_s: float = 0.0,
    width: int = 24,
    color: bool | None = None,
) -> str:
    """Format a compact emerald progress bar for terminal output."""
    enabled = use_color(color)
    clamped = max(0.0, min(100.0, percent))
    filled = int(round((clamped / 100.0) * width))
    bar = "█" * filled + "░" * (width - filled)
    speed_txt = f" ({speed_mb_s:.1f} MiB/s)" if speed_mb_s > 0 else ""
    pct_txt = f"{clamped:3.0f}%"
    bar_str = _c(BRIGHT_GREEN, f"[{bar}]", enabled)
    return f"  {bar_str} {_c(BOLD, pct_txt, enabled)} {message}{speed_txt}"


class _TerminalMenu:
    """Categorized interactive terminal menu session exposing all Androfus Linux tools."""

    def __init__(self, input_fn: Callable[[str], str], output: TextIO) -> None:
        self._input = input_fn
        self._out = output
        self._color = use_color()

    def write(self, text: str = "") -> None:
        self._out.write(text + "\n")
        self._out.flush()

    def ask(self, prompt: str, default: str = "") -> str:
        suffix = f" [{default}]" if default else ""
        raw = self._input(f"{_c(BRIGHT_GREEN, '›', self._color)} {prompt}{suffix}: ").strip()
        return raw if raw else default

    def ask_yes_no(self, prompt: str, default: bool = False) -> bool:
        hint = "Y/n" if default else "y/N"
        raw = self._input(f"{_c(AMBER, '?', self._color)} {prompt} ({hint}): ").strip().lower()
        if not raw:
            return default
        return raw in {"y", "yes", "s", "si", "sí"}

    def _safe_usb_list(self) -> list[BlockDevice]:
        try:
            return list_usb_disks()
        except Exception:  # noqa: BLE001
            return []

    def _safe_serial_count(self) -> int:
        try:
            return len(list_serial_ports())
        except Exception:  # noqa: BLE001
            return 0

    def _print_box(self, title: str, rows: list[tuple[str, str]]) -> None:
        width = 68
        self.write(_c(GREEN, f"╭─ {title} {'─' * max(1, width - len(title) - 3)}╮", self._color))
        for key, label in rows:
            key_fmt = _c(BRIGHT_GREEN, f"[{key}]", self._color)
            raw_len = len(f"  [{key}] {label}")
            pad = " " * max(1, width - raw_len)
            self.write(f"{_c(GREEN, '│', self._color)}  {key_fmt} {label}{pad}{_c(GREEN, '│', self._color)}")
        self.write(_c(GREEN, f"╰{'─' * width}╯", self._color))

    def _print_header_and_menu(self) -> None:
        usbs = self._safe_usb_list()
        serials = self._safe_serial_count()
        self.write("")
        mini_usb = (
            "   ▄████▄   ",
            "  ▄██████▄  ",
            "  ██▀ ▀███  ",
            "  ▀██████▀  ",
        )
        header_info = [
            _c(GREEN, f"ANDROFUS INTERACTIVE MENU  •  v{__version__}", self._color),
            _c(BRIGHT_GREEN, "All 23 Tools — Boot, Disk Lab, Storage, Security, Kernel & NFC", self._color),
            _c(DIM, f"Detected: {len(usbs)} removable USB drive(s)  |  {serials} serial port(s)", self._color),
            _c(DIM, "Type 'h' for help, 'g' for Desktop GUI, or '0' to exit.", self._color),
        ]
        for u_line, h_line in zip(mini_usb, header_info):
            self.write(f"  {_c(GREEN, u_line, self._color)}  {h_line}")

        self._print_box(
            "MAIN CATEGORIES",
            [
                ("1", "ISO & Boot Studio (Flash, Win11, MultiBoot, OS DL, VM, Shrink)"),
                ("2", "Disks & Forensics (Format, Partitions, Hex, Bench, Wipe, Hash)"),
                ("3", "Storage Utilities (Analyzer, Duplicates, Cleaner, Batch Rename)"),
                ("4", "Security & Network (AndroVault, Vaccine, BadUSB, Wi-Fi Server)"),
                ("5", "Hardware, Kernel & Self-Test (UART, ADB/APK, dmesg, Scripts)"),
                ("6", "Linux NFC Lab (USB Readers & NDEF URI/Text Encoder/Decoder)"),
                ("g", "Launch GTK4 Desktop GUI"),
                ("h", "Show Full Help (androfus help)"),
                ("0", "Exit (or q)"),
            ],
        )

    def _print_usb_table(self) -> list[BlockDevice]:
        try:
            devices = list_usb_disks()
        except Exception as exc:  # noqa: BLE001
            self.write(_c(RED, f"[ERROR] Could not query USB drives: {exc}", self._color))
            return []
        if not devices:
            self.write(_c(AMBER, "No safe removable USB drives detected.", self._color))
            return []
        self.write(_c(GREEN, "\nSafe Removable USB Drives:", self._color))
        for idx, dev in enumerate(devices, start=1):
            mounts = ", ".join(dev.active_mountpoints) if dev.active_mountpoints else "not mounted"
            self.write(
                f"  {_c(BRIGHT_GREEN, f'[{idx}]', self._color)} {dev.path:<12} "
                f"{format_bytes(dev.size_bytes):>10}  [{dev.transport or 'usb'}]  "
                f"{dev.vendor} {dev.model}  ({mounts})"
            )
        return devices

    def _pick_target_usb(self) -> tuple[str | None, bool]:
        devices = self._print_usb_table()
        choice = self.ask("Select USB number (or 'd' for dry-run simulation, empty to cancel)")
        if not choice:
            return None, False
        if choice.lower() in {"d", "dry", "dry-run"}:
            return "/dev/sdX_simulado", True
        if choice.isdigit():
            idx = int(choice) - 1
            if 0 <= idx < len(devices):
                dry = self.ask_yes_no("Run in safe simulation mode (--dry-run)?", default=False)
                return devices[idx].path, dry
        self.write(_c(RED, "Invalid USB selection.", self._color))
        return None, False

    def _run_helper(self, args: list[str]) -> bool:
        self.write(_c(DIM, f"$ androfus-helper {' '.join(args)}", self._color))

        def _on_event(ev: dict) -> None:
            etype = ev.get("type")
            if etype == "progress":
                self.write(
                    render_progress_bar(
                        float(ev.get("percent", 0.0)),
                        str(ev.get("message", "")),
                        float(ev.get("speed_mb_s", 0.0)),
                        color=self._color,
                    )
                )
            elif etype == "log":
                self.write(f"  {ev.get('message', '')}")

        code, result, err = run_privileged_helper(args, on_event=_on_event)
        if code == 0 and result and result.get("ok"):
            self.write(_c(GREEN, f"[OK] Completed: {result.get('data')}", self._color))
            return True
        self.write(_c(RED, f"[ERROR] Helper exited with code {code}: {err}", self._color))
        return False

    # ---- Public tool dispatcher (shared by line menu & full-screen TUI) ----
    def run_tool(self, category: str, sub: str) -> None:
        dispatch = {
            "boot": self._dispatch_boot,
            "disks": self._dispatch_disks,
            "storage": self._dispatch_storage,
            "security": self._dispatch_security,
            "hardware": self._dispatch_hardware,
            "nfc": self._dispatch_nfc,
        }
        handler = dispatch.get(category)
        if handler is None:
            raise ValueError(f"Unknown tool category: {category}")
        handler(sub)

    # ---- Category 1: ISO & Boot Studio ----
    def _menu_boot_studio(self) -> None:
        self._print_box(
            "1. ISO & BOOT STUDIO",
            [
                ("1", "Flash ISO / IMG to USB (RAW DD Mode)"),
                ("2", "Create Windows 10/11 Bootable USB (GPT/MBR + Bypass)"),
                ("3", "Androy MultiBoot Studio (GRUB2 UEFI+BIOS & /isos/)"),
                ("4", "Official OS ISO Downloader"),
                ("5", "AndroBox VM (Boot ISO or USB in QEMU/KVM)"),
                ("6", "Ghost Read-Only Mounter & Image Shrinker (zstd/xz/trim)"),
                ("7", "Inspect ISO / IMG Metadata"),
                ("0", "Back to main menu"),
            ],
        )
        sub = self.ask("Boot Studio option", default="0")
        self._dispatch_boot(sub)

    def _dispatch_boot(self, sub: str) -> None:
        if sub == "1":
            iso_path = self.ask("Path to ISO or IMG file")
            if not iso_path or not os.path.isfile(iso_path):
                self.write(_c(RED, "Image file not found.", self._color))
                return
            dev_path, dry = self._pick_target_usb()
            if not dev_path:
                return
            verify = self.ask_yes_no("Verify SHA-256 after flashing?", default=False)
            if dry or self.ask_yes_no(f"ERASE ALL DATA on {dev_path}?"):
                args = ["flash-raw", "--iso", iso_path, "--device", dev_path]
                if verify:
                    args.append("--verify")
                if dry:
                    args.append("--dry-run")
                self._run_helper(args)
        elif sub == "2":
            iso_path = self.ask("Path to Windows 10/11 ISO")
            if not iso_path or not os.path.isfile(iso_path):
                self.write(_c(RED, "ISO file not found.", self._color))
                return
            dev_path, dry = self._pick_target_usb()
            if not dev_path:
                return
            scheme = self.ask("Partition scheme (gpt/mbr)", default="gpt").lower()
            label = self.ask("Volume label", default="ANDROFUS_WIN")
            bypass = self.ask_yes_no("Inject Win11 bypass XML?", default=True)
            if dry or self.ask_yes_no(f"ERASE ALL DATA on {dev_path}?"):
                args = ["flash-windows", "--iso", iso_path, "--device", dev_path, "--scheme", scheme, "--label", label]
                if not bypass:
                    args.append("--no-bypass")
                if dry:
                    args.append("--dry-run")
                self._run_helper(args)
        elif sub == "3":
            self.write("  [a] Init MultiBoot USB  [b] List /isos/  [c] Copy ISO  [d] Preview grub.cfg")
            op = self.ask("MultiBoot action", default="d").lower()
            if op == "a":
                dev_path, dry = self._pick_target_usb()
                if dev_path:
                    fs = self.ask("FS (exfat/fat32/ntfs/ext4)", default="exfat")
                    lbl = self.ask("Label", default="ANDROFUS_ISO")
                    args = ["create-multiboot", "--device", dev_path, "--fs", fs, "--label", lbl]
                    if dry:
                        args.append("--dry-run")
                    if dry or self.ask_yes_no(f"ERASE ALL DATA on {dev_path}?"):
                        self._run_helper(args)
            elif op == "b":
                mp = self.ask("USB mountpoint")
                for name, sz in list_multiboot_isos(mp):
                    self.write(f"  • {name} ({format_bytes(sz)})")
            elif op == "c":
                src = self.ask("Source ISO")
                mp = self.ask("USB mountpoint")
                if os.path.isfile(src) and os.path.isdir(mp):
                    dst = copy_iso_to_multiboot(src, mp)
                    self.write(_c(GREEN, f"[OK] Copied to {dst}", self._color))
            elif op == "d":
                self.write(generate_grub_cfg(self.ask("Label", default="ANDROFUS_ISO")))
        elif sub == "4":
            for idx, entry in enumerate(OS_CATALOG, start=1):
                self.write(f"  [{idx}] {entry.name} ({entry.approx_size}) — {entry.category}")
            pick = self.ask("Select ISO number to download (empty to cancel)")
            if pick.isdigit() and 1 <= int(pick) <= len(OS_CATALOG):
                entry = OS_CATALOG[int(pick) - 1]
                dst = self.ask("Destination file path", default=os.path.join(os.path.expanduser("~"), os.path.basename(entry.url)))
                download_iso(entry.url, dst, progress_cb=lambda p, m, s: self.write(render_progress_bar(p, m, s, color=self._color)))
        elif sub == "5":
            caps = detect_vm_capabilities()
            self.write(f"QEMU: {caps.qemu_path or 'Not installed'} | KVM: {caps.kvm_available} | OVMF: {bool(caps.ovmf_code_path)}")
            iso_path = self.ask("Path to bootable ISO (empty to cancel)")
            if iso_path:
                proc = launch_vm(iso_path, source_type="iso")
                self.write(_c(GREEN, f"[VM] Started PID {proc.pid}", self._color))
        elif sub == "6":
            self.write("  [a] Mount ISO RO  [b] Unmount  [c] List mounts  [d] Shrink/Compress image")
            op = self.ask("Action", default="c").lower()
            if op == "a":
                src = self.ask("ISO/IMG path")
                mp = self.ask("Mountpoint", default="/mnt/androfus_ro")
                dry = self.ask_yes_no("Dry-run?", default=False)
                args = ["mount-ro", "--source", src, "--mountpoint", mp, "--loop"] + (["--dry-run"] if dry else [])
                self._run_helper(args)
            elif op == "b":
                mp = self.ask("Mountpoint", default="/mnt/androfus_ro")
                self._run_helper(["unmount-path", "--mountpoint", mp])
            elif op == "c":
                for m in list_active_mounts(filter_prefix=None):
                    if m.source.startswith(("/dev/sd", "/dev/loop")):
                        self.write(f"  • {m.source} -> {m.target} ({m.fstype}, {m.options})")
            elif op == "d":
                src = self.ask("Source .img/.iso path")
                method = self.ask("Method (zstd/xz/gzip/trim)", default="zstd")
                dst = self.ask("Destination path", default=f"{src}.{method}")
                res = shrink_and_compress_image(src, dst, method=method)
                self.write(_c(GREEN, f"[OK] {res}", self._color))
        elif sub == "7":
            path = self.ask("Path to ISO or IMG file")
            if not path or not os.path.isfile(path):
                self.write(_c(RED, "File not found.", self._color))
                return
            info = inspect_image(path)
            self.write(_c(GREEN, "\nImage Analysis:", self._color))
            self.write(f"  File       : {info.filename}")
            self.write(f"  Size       : {format_bytes(info.size_bytes)}")
            self.write(f"  Kind       : {info.kind.upper()}")
            self.write(f"  Mode       : {info.recommended_mode.upper()}")
            self.write(f"  Large WIM  : {'Yes (> 4 GiB)' if info.has_large_wim else 'No'}")
            self.write(f"  Summary    : {info.summary}")

    # ---- Category 2: Disks & Forensics ----
    def _menu_disks_forensics(self) -> None:
        self._print_box(
            "2. DISKS & FORENSICS",
            [
                ("1", "List & Inspect Removable USB Drives"),
                ("2", "Format USB Drive (exFAT / FAT32 / NTFS / ext4)"),
                ("3", "Partition Manager (Inspect / Create GPT-MBR / Add / Delete)"),
                ("4", "Hex Sector Viewer & Boot Signature Decoder"),
                ("5", "Bad-Sectors Scanner & 1:1 IMG Cloner"),
                ("6", "USB Benchmark Pro & Fake-Capacity Detector"),
                ("7", "Secure Data Wiper (Zero / Random / DoD-3 / Free Space)"),
                ("8", "File Checksum Verifier (SHA-256 / SHA-512 / MD5 / SHA-1)"),
                ("0", "Back to main menu"),
            ],
        )
        sub = self.ask("Disks & Forensics option", default="0")
        self._dispatch_disks(sub)

    def _dispatch_disks(self, sub: str) -> None:
        if sub == "1":
            self._print_usb_table()
        elif sub == "2":
            dev_path, dry = self._pick_target_usb()
            if dev_path:
                fs = self.ask("Filesystem (exfat/fat32/ntfs/ext4)", default="exfat")
                sch = self.ask("Scheme (gpt/mbr)", default="gpt")
                lbl = self.ask("Label", default="ANDROFUS")
                if dry or self.ask_yes_no(f"FORMAT {dev_path}?"):
                    args = ["format", "--device", dev_path, "--fs", fs, "--scheme", sch, "--label", lbl]
                    if dry:
                        args.append("--dry-run")
                    self._run_helper(args)
        elif sub == "3":
            dev_path, dry = self._pick_target_usb()
            if not dev_path:
                return
            op = self.ask("Action (inspect/table/add/delete)", default="inspect").lower()
            if op == "inspect" and not dry:
                rep = inspect_disk_partitions(dev_path)
                self.write(f"Table: {rep.table_type}\n{rep.raw_summary}")
            elif op == "table":
                sch = self.ask("Scheme (gpt/mbr)", default="gpt")
                args = ["partition-table", "--device", dev_path, "--scheme", sch] + (["--dry-run"] if dry else [])
                self._run_helper(args)
            elif op == "add":
                fs = self.ask("FS", default="fat32")
                args = ["partition-add", "--device", dev_path, "--fs", fs] + (["--dry-run"] if dry else [])
                self._run_helper(args)
            elif op == "delete":
                num = self.ask("Partition number", default="1")
                args = ["partition-delete", "--device", dev_path, "--number", num] + (["--dry-run"] if dry else [])
                self._run_helper(args)
        elif sub == "4":
            src = self.ask("File path (or leave empty to pick USB)")
            lba = int(self.ask("LBA sector", default="0"))
            if src and os.path.isfile(src):
                res = read_file_or_device_sectors(src, lba=lba, count=1)
                self.write("Signatures: " + " | ".join(res.signatures))
                self.write(res.hex_dump)
            else:
                dev_path, dry = self._pick_target_usb()
                if dev_path:
                    args = ["read-sector", "--device", dev_path, "--lba", str(lba)] + (["--dry-run"] if dry else [])
                    self._run_helper(args)
        elif sub == "5":
            op = self.ask("scan or clone", default="scan").lower()
            dev_path, dry = self._pick_target_usb()
            if not dev_path:
                return
            if op == "clone":
                out_img = self.ask("Output .img", default="androfus_backup.img")
                args = ["clone-to-img", "--device", dev_path, "--output", out_img] + (["--dry-run"] if dry else [])
            else:
                args = ["scan-badblocks", "--device", dev_path] + (["--dry-run"] if dry else [])
            self._run_helper(args)
        elif sub == "6":
            mp = self.ask("Mounted USB directory")
            if not os.path.isdir(mp):
                self.write(_c(RED, "Directory not found.", self._color))
                return
            op = self.ask("bench or fake-test", default="bench").lower()
            mb = int(self.ask("Size in MiB", default="32"))
            if op == "fake-test":
                res_f = run_fake_capacity_test(mp, size_mb=mb)
                self.write(res_f.summary)
            else:
                res_b = run_usb_benchmark(mp, size_mb=mb)
                self.write(f"Write: {res_b.write_mb_s} MiB/s | Read: {res_b.read_mb_s} MiB/s")
        elif sub == "7":
            op = self.ask("disk (destructive) or freespace", default="disk").lower()
            if op == "freespace":
                mp = self.ask("Mounted directory")
                out = wipe_free_space(mp, mode="zero", max_mb=32)
                self.write(f"[OK] {out}")
            else:
                dev_path, dry = self._pick_target_usb()
                if dev_path:
                    mode = self.ask("Mode (zero/random/dod3)", default="zero")
                    if dry or self.ask_yes_no(f"WIPE ALL DATA on {dev_path}?"):
                        args = ["secure-wipe", "--device", dev_path, "--mode", mode] + (["--dry-run"] if dry else [])
                        self._run_helper(args)
        elif sub == "8":
            path = self.ask("File path to checksum")
            if path and os.path.isfile(path):
                algo = self.ask("Algorithm (sha256/sha512/md5/sha1)", default="sha256").lower()
                expected = self.ask("Expected hash (optional)").lower()
                digest = compute_checksum(path, algo)
                self.write(f"  {algo.upper()}: {digest}")
                if expected:
                    self.write(_c(GREEN if digest == expected else RED, "  MATCH!" if digest == expected else "  MISMATCH!", self._color))

    # ---- Category 3: Storage Utilities ----
    def _menu_storage(self) -> None:
        self._print_box(
            "3. STORAGE UTILITIES",
            [
                ("1", "Storage Analyzer (Categories, Top Folders, Largest Files)"),
                ("2", "SHA-256 Duplicate Finder & Cleaner"),
                ("3", "USB Junk Cleaner (.DS_Store, ._, Thumbs.db, $RECYCLE.BIN)"),
                ("4", "Batch File Renamer"),
                ("0", "Back to main menu"),
            ],
        )
        sub = self.ask("Storage option", default="0")
        self._dispatch_storage(sub)

    def _dispatch_storage(self, sub: str) -> None:
        if sub not in {"1", "2", "3", "4"}:
            return
        folder = self.ask("Target directory")
        if not folder or not os.path.isdir(folder):
            self.write(_c(RED, "Directory not found.", self._color))
            return
        if sub == "1":
            rep = analyze_storage(folder)
            self.write(f"Total: {format_bytes(rep.total_bytes)} | Files: {rep.file_count} | Dirs: {rep.dir_count}")
            for cat, sz in rep.categories.items():
                self.write(f"  {cat:<18} {format_bytes(sz)}")
        elif sub == "2":
            groups, reclaim = find_duplicates(folder)
            self.write(f"Groups: {len(groups)} | Reclaimable: {format_bytes(reclaim)}")
            for g in groups:
                self.write(f"  [{format_bytes(g.size_bytes)}] {', '.join(g.paths)}")
        elif sub == "3":
            junk = scan_usb_junk(folder)
            self.write(f"Found {len(junk)} junk items.")
            for p, sz in junk:
                self.write(f"  • {p} ({format_bytes(sz)})")
            if junk and self.ask_yes_no("Delete detected junk?", default=False):
                cnt, _ = clean_usb_junk([p for p, _ in junk])
                self.write(f"Cleaned {cnt} items.")
        elif sub == "4":
            prefix = self.ask("Prefix")
            suffix = self.ask("Suffix")
            seq = self.ask_yes_no("Add sequence number?", default=False)
            plan = preview_batch_rename(folder, prefix=prefix, suffix=suffix, number_seq=seq)
            for op in plan:
                self.write(f"  {os.path.basename(op.src)} -> {os.path.basename(op.dst)}")
            if plan and self.ask_yes_no("Apply rename plan?", default=False):
                cnt, _ = apply_batch_rename(plan)
                self.write(f"Renamed {cnt} files.")

    # ---- Category 4: Security & Network ----
    def _menu_security_net(self) -> None:
        self._print_box(
            "4. SECURITY & NETWORK",
            [
                ("1", "AndroVault AES-256-GCM Encrypt (.avlt)"),
                ("2", "AndroVault AES-256-GCM Decrypt (.avlt)"),
                ("3", "Autorun Vaccine & USB Malware Triage / Quarantine"),
                ("4", "BadUSB Guard (List Connected USB HID Keyboards/Devices)"),
                ("5", "Wi-Fi USB HTTP Server (Share Folder over LAN)"),
                ("0", "Back to main menu"),
            ],
        )
        sub = self.ask("Security & Network option", default="0")
        self._dispatch_security(sub)

    def _dispatch_security(self, sub: str) -> None:
        if sub == "1":
            src = self.ask("File or folder to encrypt")
            dst = self.ask("Output .avlt path", default=f"{src}.avlt")
            pwd = self.ask("Vault password")
            self.write(str(encrypt_to_vault(src, dst, pwd)))
        elif sub == "2":
            src = self.ask("Path to .avlt file")
            out_dir = self.ask("Output folder", default=".")
            pwd = self.ask("Vault password")
            self.write(str(decrypt_from_vault(src, out_dir, pwd)))
        elif sub == "3":
            mp = self.ask("Mounted USB directory")
            self.write(f"Vaccine status: {check_autorun_vaccine(mp)}")
            if self.ask_yes_no("Apply Autorun Vaccine?", default=True):
                self.write(str(apply_autorun_vaccine(mp)))
            findings = scan_usb_malware(mp)
            self.write(f"Malware triage alerts: {len(findings)}")
            for f in findings:
                self.write(f"  [{f.severity}] {f.reason}: {f.path}")
            if findings and self.ask_yes_no("Move flagged files to quarantine?", default=False):
                moved, _ = quarantine_files(mp, [f.path for f in findings])
                self.write(f"Quarantined {moved} files.")
        elif sub == "4":
            devs = list_usb_hid_devices()
            self.write(f"USB HID devices ({len(devs)}):")
            for d in devs:
                self.write(f"  • [{d.vid_pid}] {d.manufacturer} {d.product} ({d.interface_info})")
        elif sub == "5":
            folder = self.ask("Folder to share", default=os.getcwd())
            port = int(self.ask("Port", default="8080"))
            pin = self.ask("Optional PIN (empty for open)")
            srv = WifiUsbServer(folder, port=port, pin=pin)
            url = srv.start()
            self.write(_c(GREEN, f"Serving {folder} at {url}", self._color))
            self.ask("Press Enter to stop HTTP server")
            srv.stop()

    # ---- Category 5: Hardware, Kernel & Triage ----
    def _menu_hardware_kernel(self) -> None:
        self._print_box(
            "5. HARDWARE, KERNEL & SELF-TEST",
            [
                ("1", "List Serial UART Ports (/dev/ttyUSB*, /dev/ttyACM*)"),
                ("2", "ADB & Fastboot Devices + Run Command / Extract APK"),
                ("3", "USB Hardware Descriptors (sysfs VID:PID & Power)"),
                ("4", "Recent Kernel USB Logs (dmesg / journalctl)"),
                ("5", "Power & Thermal Sensors"),
                ("6", "System Self-Test (Auto-Triage Dependencies)"),
                ("7", "Script Runner (Presets & Custom Bash)"),
                ("0", "Back to main menu"),
            ],
        )
        sub = self.ask("Hardware / Kernel option", default="0")
        self._dispatch_hardware(sub)

    def _dispatch_hardware(self, sub: str) -> None:
        if sub == "1":
            ports = list_serial_ports() or []
            if not ports:
                self.write("No serial UART ports detected.")
                return
            for p in ports:
                self.write(f"  • {p.display_name}")
        elif sub == "2":
            devices, tools = list_android_devices()
            self.write(f"Tools: adb={tools.get('adb') or 'missing'}, fastboot={tools.get('fastboot') or 'missing'}")
            for d in devices:
                self.write(f"  • {d.display_name}")
            action = self.ask("Action: 'cmd', 'apk', or Enter to skip")
            if action == "cmd":
                raw = self.ask("Command (e.g. adb shell getprop ro.product.model)")
                if raw:
                    tokens = shlex.split(raw)
                    mode = tokens[0] if tokens[0] in {"adb", "fastboot"} else "adb"
                    if tokens[0] in {"adb", "fastboot"}:
                        tokens = tokens[1:]
                    rc, out = run_fastboot_command(None, tokens) if mode == "fastboot" else run_adb_command(None, tokens)
                    self.write(out or f"(code {rc})")
            elif action == "apk":
                pkgs, err = list_installed_packages(None)
                for p in pkgs[:30]:
                    self.write(f"  • {p}")
                if err:
                    self.write(err)
                pkg = self.ask("Package name to pull")
                if pkg:
                    ok, msg = extract_apk(None, pkg, self.ask("Output dir", default="."))
                    self.write(msg)
        elif sub == "3":
            for d in list_usb_descriptors():
                self.write(f"  [{d.vid_pid}] {d.manufacturer} {d.product} | {d.speed_mbps} Mbps | {d.max_power}")
        elif sub == "4":
            self.write(read_recent_kernel_usb_logs())
        elif sub == "5":
            data = read_power_and_thermals()
            for k, vals in data.items():
                self.write(f"[{k}]")
                for v in vals:
                    self.write(f"  • {v}")
        elif sub == "6":
            for c in run_system_self_test():
                hint = f" -> {c.fix_hint}" if c.fix_hint else ""
                self.write(f"  [{c.status:<16}] {c.name:<22} {c.detail}{hint}")
        elif sub == "7":
            for idx, p in enumerate(SCRIPT_PRESETS, start=1):
                self.write(f"  [{idx}] {p.title}")
            pick = self.ask("Preset number (or 'c' for custom bash)", default="1")
            if pick.isdigit() and 1 <= int(pick) <= len(SCRIPT_PRESETS):
                code_txt = SCRIPT_PRESETS[int(pick) - 1].code
            else:
                code_txt = self.ask("Bash command")
            rc, out = run_script(code_txt)
            self.write(out + f"\n(exit {rc})")

    # ---- Category 6: NFC Lab ----
    def _menu_nfc(self) -> None:
        self._print_box(
            "6. LINUX NFC LAB",
            [
                ("1", "Detect USB NFC Readers & Scan Tag"),
                ("2", "Encode NDEF URI or Text to HEX"),
                ("3", "Decode NDEF HEX Payload"),
                ("0", "Back to main menu"),
            ],
        )
        sub = self.ask("NFC option", default="0")
        self._dispatch_nfc(sub)

    def _dispatch_nfc(self, sub: str) -> None:
        if sub == "1":
            env = detect_nfc_environment()
            self.write(f"Readers: {env['readers'] or 'None'} | pcsc_scan={env['pcsc_scan']} | nfc-list={env['nfc_list']}")
            _ok, msg = scan_nfc_tag()
            self.write(msg)
        elif sub == "2":
            kind = self.ask("uri or text", default="uri").lower()
            val = self.ask("Content")
            raw = encode_ndef_text(val) if kind == "text" else encode_ndef_uri(val)
            self.write(f"NDEF HEX ({len(raw)} bytes): {raw.hex().upper()}")
        elif sub == "3":
            raw_hex = self.ask("NDEF HEX string").replace(" ", "")
            for rec in decode_ndef_message(bytes.fromhex(raw_hex)):
                self.write(f"  [{rec.record_type}] {rec.payload_text}")

    def run(self) -> int:
        while True:
            self._print_header_and_menu()
            try:
                choice = self.ask("Select category", default="0").lower()
            except (EOFError, KeyboardInterrupt):
                self.write("")
                self.write(_c(GREEN, "Goodbye from Androfus!", self._color))
                return 0

            if choice in {"0", "q", "quit", "exit"}:
                self.write(_c(GREEN, "Goodbye from Androfus!", self._color))
                return 0
            if choice == "1":
                self._menu_boot_studio()
            elif choice == "2":
                self._menu_disks_forensics()
            elif choice == "3":
                self._menu_storage()
            elif choice == "4":
                self._menu_security_net()
            elif choice == "5":
                self._menu_hardware_kernel()
            elif choice == "6":
                self._menu_nfc()
            elif choice in {"g", "gui"}:
                from androfus.ui.window import run_gui

                return run_gui(["androfus"])
            elif choice in {"h", "help", "?"}:
                self.write(render_full_help(color=self._color))
            else:
                self.write(_c(AMBER, f"Unknown option: {choice!r}. Enter 0-6, g, or h.", self._color))


def run_interactive_menu(
    input_fn: Callable[[str], str] = input,
    output_stream: TextIO | None = None,
) -> int:
    """Start the categorized interactive Androfus terminal menu."""
    session = _TerminalMenu(input_fn=input_fn, output=output_stream or sys.stdout)
    return session.run()
