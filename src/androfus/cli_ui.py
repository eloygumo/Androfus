"""Terminal UI: green welcome banner, rich `androfus help`, and interactive `--menu`."""

from __future__ import annotations

import os
import shlex
import sys
from typing import Callable, TextIO

from androfus import HOMEPAGE, __version__
from androfus.core.adb_lab import list_android_devices, run_adb_command, run_fastboot_command
from androfus.core.disks import BlockDevice, format_bytes, list_usb_disks
from androfus.core.iso import compute_checksum, inspect_image
from androfus.core.multiboot import copy_iso_to_multiboot, generate_grub_cfg, list_multiboot_isos
from androfus.core.privileged import run_privileged_helper
from androfus.core.serial_lab import list_serial_ports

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
        _c(BRIGHT_GREEN, "Disk Lab & UART/ADB Hardware Toolkit.", enabled),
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
    """Return the full `androfus help` output with commands, modules, and safety tips."""
    enabled = use_color(color)
    banner = render_welcome_banner(color=enabled)

    def sec(title: str) -> str:
        return _c(GREEN, f"══ {title} {'═' * max(2, 60 - len(title))}", enabled)

    def cmd(name: str, desc: str) -> str:
        return f"  {_c(BRIGHT_GREEN, f'{name:<28}', enabled)} {desc}"

    body = [
        "",
        sec("COMMANDS"),
        cmd("androfus", "Open the GTK4 / Libadwaita GUI (auto-opens --menu if headless)"),
        cmd("androfus --menu  (-m, menu)", "Launch the interactive terminal menu for all v1.0 tools"),
        cmd("androfus help    (-h, --help)", "Show this complete help guide and exit"),
        cmd("androfus welcome (--welcome)", "Display the green welcome banner and quick tips"),
        cmd("androfus --list-usb", "List detected safe removable USB drives"),
        cmd("androfus --inspect <ISO>", "Analyze an ISO/IMG file and print JSON metadata"),
        cmd("androfus --hash <FILE>", "Calculate the SHA-256 checksum of a file"),
        cmd("androfus --version", "Print the installed Androfus version"),
        "",
        sec("AVAILABLE MODULES (v1.0)"),
        f"  {_c(BOLD, '1. ISO-to-USB Flasher', enabled)}",
        "     - Raw DD Writer for Debian, Ubuntu, Fedora, Arch, Kali, Tails, Clonezilla & .img",
        "     - Windows 10/11 USB Builder (GPT/MBR, auto install.wim split & Win11 bypass XML)",
        f"  {_c(BOLD, '2. Androy MultiBoot Studio', enabled)}",
        "     - Dual GRUB2 UEFI (x86_64-efi) + Legacy BIOS (i386-pc) with dynamic /isos/ scan",
        "     - Add or remove ISOs on mounted MultiBoot sticks without reformatting",
        f"  {_c(BOLD, '3. Disk Lab & Integrity', enabled)}",
        "     - USB Formatter (exFAT, FAT32, NTFS, ext4) with GPT/MBR & quick/deep wipe",
        "     - Read-only Bad-Sector Scanner, 1:1 IMG Cloner & SHA-256/512/MD5/SHA-1 checker",
        f"  {_c(BOLD, '4. Hardware Lab', enabled)}",
        "     - Serial UART ports discovery (/dev/ttyUSB*, /dev/ttyACM*) & console in GUI",
        "     - ADB & Fastboot device inspector and command runner",
        "",
        sec("SAFETY & TIPS"),
        "  • Privileged disk writes run inside /usr/libexec/androfus-helper via Polkit (pkexec).",
        "  • System disks hosting /, /boot, /home, or internal SATA/NVMe are strictly blocked.",
        "  • For UART serial ports without sudo: sudo usermod -aG dialout $USER (then re-login).",
        f"  • Optional system tools: {_c(DIM, 'sudo apt install wimtools grub-pc-bin grub-efi-amd64-bin', enabled)}",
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
    """Interactive terminal menu session for Androfus."""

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
            _c(BRIGHT_GREEN, "Androfus Interactive Terminal Menu", self._color),
            _c(DIM, f"Detected: {len(usbs)} removable USB drive(s)  |  {serials} serial port(s)", self._color),
            _c(DIM, "Type 'h' for help, 'g' for Desktop GUI, or '0' to exit.", self._color),
        ]
        for u_line, h_line in zip(mini_usb, header_info):
            self.write(f"  {_c(GREEN, u_line, self._color)}  {h_line}")

        rows = [
            ("1", "List & Inspect Removable USB Drives"),
            ("2", "Flash ISO / IMG to USB (RAW DD Mode)"),
            ("3", "Create Windows 10/11 Bootable USB (UEFI/BIOS + Bypass)"),
            ("4", "Androy MultiBoot Studio (GRUB2 UEFI+BIOS & /isos/)"),
            ("5", "Format USB Drive (exFAT / FAT32 / NTFS / ext4)"),
            ("6", "Disk Diagnostics (Bad-Sectors Scan & 1:1 IMG Clone)"),
            ("7", "File Checksum Verifier (SHA-256 / SHA-512 / MD5 / SHA-1)"),
            ("8", "Inspect ISO / IMG Metadata"),
            ("9", "Hardware Lab (Serial UART Ports & ADB / Fastboot)"),
            ("g", "Launch GTK4 Desktop GUI"),
            ("h", "Show Full Help (androfus help)"),
            ("0", "Exit (or q)"),
        ]
        width = 64
        top = _c(GREEN, f"╭{'─' * width}╮", self._color)
        bot = _c(GREEN, f"╰{'─' * width}╯", self._color)
        self.write(top)
        for key, label in rows:
            key_fmt = _c(BRIGHT_GREEN, f"[{key}]", self._color)
            raw_len = len(f"  [{key}] {label}")
            pad = " " * max(1, width - raw_len)
            self.write(f"{_c(GREEN, '│', self._color)}  {key_fmt} {label}{pad}{_c(GREEN, '│', self._color)}")
        self.write(bot)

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

    def _action_flash_raw(self) -> None:
        iso_path = self.ask("Path to ISO or IMG file")
        if not iso_path or not os.path.isfile(iso_path):
            self.write(_c(RED, "Image file not found.", self._color))
            return
        dev_path, dry = self._pick_target_usb()
        if not dev_path:
            return
        verify = self.ask_yes_no("Verify SHA-256 after flashing?", default=False)
        if not dry and not self.ask_yes_no(f"ERASE ALL DATA on {dev_path} and write {os.path.basename(iso_path)}?"):
            self.write("Cancelled.")
            return
        args = ["flash-raw", "--iso", iso_path, "--device", dev_path]
        if verify:
            args.append("--verify")
        if dry:
            args.append("--dry-run")
        self._run_helper(args)

    def _action_flash_windows(self) -> None:
        iso_path = self.ask("Path to Windows 10/11 ISO file")
        if not iso_path or not os.path.isfile(iso_path):
            self.write(_c(RED, "ISO file not found.", self._color))
            return
        dev_path, dry = self._pick_target_usb()
        if not dev_path:
            return
        scheme = self.ask("Partition scheme (gpt/mbr)", default="gpt").lower()
        if scheme not in {"gpt", "mbr"}:
            self.write(_c(RED, "Invalid scheme. Choose gpt or mbr.", self._color))
            return
        label = self.ask("Volume label", default="ANDROFUS_WIN")
        bypass = self.ask_yes_no("Inject Windows 11 bypass (TPM/RAM/SecureBoot/NRO)?", default=True)
        if not dry and not self.ask_yes_no(f"ERASE ALL DATA on {dev_path} for Windows USB?"):
            self.write("Cancelled.")
            return
        args = ["flash-windows", "--iso", iso_path, "--device", dev_path, "--scheme", scheme, "--label", label]
        if not bypass:
            args.append("--no-bypass")
        if dry:
            args.append("--dry-run")
        self._run_helper(args)

    def _action_multiboot(self) -> None:
        self.write(_c(GREEN, "\nAndroy MultiBoot Studio:", self._color))
        self.write("  [1] Initialize new MultiBoot USB (GRUB2 UEFI + BIOS)")
        self.write("  [2] List ISOs on a mounted MultiBoot USB")
        self.write("  [3] Copy an ISO into mounted USB /isos/ folder")
        self.write("  [4] Preview generated grub.cfg")
        sub = self.ask("Choose MultiBoot option")
        if sub == "1":
            dev_path, dry = self._pick_target_usb()
            if not dev_path:
                return
            fs = self.ask("Data partition filesystem (exfat/fat32/ntfs/ext4)", default="exfat").lower()
            label = self.ask("Data partition label", default="ANDROFUS_ISO")
            if not dry and not self.ask_yes_no(f"ERASE ALL DATA on {dev_path} to create MultiBoot?"):
                self.write("Cancelled.")
                return
            args = ["create-multiboot", "--device", dev_path, "--fs", fs, "--label", label]
            if dry:
                args.append("--dry-run")
            self._run_helper(args)
        elif sub == "2":
            mp = self.ask("USB mountpoint path (e.g. /media/user/ANDROFUS_ISO)")
            isos = list_multiboot_isos(mp)
            if not isos:
                self.write(_c(AMBER, "No ISOs found in <mountpoint>/isos/.", self._color))
                return
            for name, size in isos:
                self.write(f"  • {name} ({format_bytes(size)})")
        elif sub == "3":
            iso_path = self.ask("Source ISO file path")
            mp = self.ask("Target USB mountpoint path")
            if not os.path.isfile(iso_path) or not os.path.isdir(mp):
                self.write(_c(RED, "Invalid source ISO or mountpoint path.", self._color))
                return
            dst = copy_iso_to_multiboot(
                iso_path,
                mp,
                progress_cb=lambda p, m, s: self.write(render_progress_bar(p, m, s, color=self._color)),
            )
            self.write(_c(GREEN, f"[OK] Copied to {dst}", self._color))
        elif sub == "4":
            label = self.ask("Partition label for grub.cfg", default="ANDROFUS_ISO")
            self.write(generate_grub_cfg(label))

    def _action_format(self) -> None:
        dev_path, dry = self._pick_target_usb()
        if not dev_path:
            return
        fs = self.ask("Filesystem (exfat/fat32/ntfs/ext4)", default="exfat").lower()
        scheme = self.ask("Partition table (gpt/mbr)", default="gpt").lower()
        label = self.ask("Volume label", default="ANDROFUS")
        deep = self.ask_yes_no("Zero first 32 MiB before formatting?", default=False)
        if not dry and not self.ask_yes_no(f"ERASE AND FORMAT {dev_path} as {fs.upper()}?"):
            self.write("Cancelled.")
            return
        args = ["format", "--device", dev_path, "--fs", fs, "--scheme", scheme, "--label", label]
        if deep:
            args.append("--full-wipe")
        if dry:
            args.append("--dry-run")
        self._run_helper(args)

    def _action_diagnostics(self) -> None:
        self.write(_c(GREEN, "\nDisk Diagnostics:", self._color))
        self.write("  [1] Non-destructive Bad-Sectors Scan")
        self.write("  [2] Clone USB 1:1 to .img file")
        sub = self.ask("Choose diagnostics option")
        if sub == "1":
            dev_path, dry = self._pick_target_usb()
            if not dev_path:
                return
            args = ["scan-badblocks", "--device", dev_path]
            if dry:
                args.append("--dry-run")
            self._run_helper(args)
        elif sub == "2":
            dev_path, dry = self._pick_target_usb()
            if not dev_path:
                return
            out_img = self.ask("Output .img file path", default="androfus_backup.img")
            args = ["clone-to-img", "--device", dev_path, "--output", out_img]
            if dry:
                args.append("--dry-run")
            self._run_helper(args)

    def _action_hash(self) -> None:
        path = self.ask("File path to checksum")
        if not path or not os.path.isfile(path):
            self.write(_c(RED, "File not found.", self._color))
            return
        algo = self.ask("Algorithm (sha256/sha512/md5/sha1)", default="sha256").lower()
        expected = self.ask("Expected hash to compare (optional)").lower()
        digest = compute_checksum(path, algo)
        self.write(f"  {_c(BRIGHT_GREEN, algo.upper(), self._color)}: {digest}")
        if expected:
            if digest.lower() == expected:
                self.write(_c(GREEN, "  MATCH: Checksum verified!", self._color))
            else:
                self.write(_c(RED, "  MISMATCH: Checksum does NOT match expected hash.", self._color))

    def _action_inspect_iso(self) -> None:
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

    def _action_hardware_lab(self) -> None:
        self.write(_c(GREEN, "\nHardware Lab:", self._color))
        self.write("  [1] List Serial UART ports (/dev/ttyUSB*, /dev/ttyACM*)")
        self.write("  [2] List ADB & Fastboot Android devices")
        self.write("  [3] Run an ADB / Fastboot command")
        sub = self.ask("Choose Hardware Lab option")
        if sub == "1":
            ports = list_serial_ports()
            if not ports:
                self.write(_c(AMBER, "No serial UART ports detected.", self._color))
                return
            for p in ports:
                self.write(f"  • {p.display_name}")
        elif sub == "2":
            devices, tools = list_android_devices()
            self.write(f"  Tools: adb={tools.get('adb') or 'missing'}, fastboot={tools.get('fastboot') or 'missing'}")
            if not devices:
                self.write(_c(AMBER, "No Android devices detected.", self._color))
                return
            for d in devices:
                self.write(f"  • {d.display_name}")
        elif sub == "3":
            raw = self.ask("Command (e.g. adb shell getprop ro.product.model  or  fastboot devices)")
            if not raw:
                return
            tokens = shlex.split(raw)
            mode = "adb"
            if tokens[0] in {"adb", "fastboot"}:
                mode = tokens[0]
                tokens = tokens[1:]
            if not tokens:
                return
            code, out = run_fastboot_command(None, tokens) if mode == "fastboot" else run_adb_command(None, tokens)
            self.write(out or f"(exit code {code})")

    def run(self) -> int:
        while True:
            self._print_header_and_menu()
            try:
                choice = self.ask("Select option", default="0").lower()
            except (EOFError, KeyboardInterrupt):
                self.write("")
                self.write(_c(GREEN, "Goodbye from Androfus!", self._color))
                return 0

            if choice in {"0", "q", "quit", "exit"}:
                self.write(_c(GREEN, "Goodbye from Androfus!", self._color))
                return 0
            if choice == "1":
                self._print_usb_table()
            elif choice == "2":
                self._action_flash_raw()
            elif choice == "3":
                self._action_flash_windows()
            elif choice == "4":
                self._action_multiboot()
            elif choice == "5":
                self._action_format()
            elif choice == "6":
                self._action_diagnostics()
            elif choice == "7":
                self._action_hash()
            elif choice == "8":
                self._action_inspect_iso()
            elif choice == "9":
                self._action_hardware_lab()
            elif choice in {"g", "gui"}:
                from androfus.ui.window import run_gui

                return run_gui(["androfus"])
            elif choice in {"h", "help", "?"}:
                self.write(render_full_help(color=self._color))
            else:
                self.write(_c(AMBER, f"Unknown option: {choice!r}. Enter 0-9, g, or h.", self._color))


def run_interactive_menu(
    input_fn: Callable[[str], str] = input,
    output_stream: TextIO | None = None,
) -> int:
    """Start the interactive Androfus terminal menu."""
    session = _TerminalMenu(input_fn=input_fn, output=output_stream or sys.stdout)
    return session.run()
