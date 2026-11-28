"""Terminal UI: green pendrive welcome banner, full `androfus help`, and 15-module USB `--menu`."""

from __future__ import annotations

import os
import sys
from typing import Callable, TextIO

from androfus import HOMEPAGE, __version__
from androfus.core.adb_lab import extract_apk, list_android_devices, list_installed_packages, run_adb_command, run_fastboot_command
from androfus.core.benchmark_lab import compare_benchmarks, load_benchmark_history, run_fake_capacity_test, run_full_benchmark_suite
from androfus.core.config import get_app_name, set_app_name
from androfus.core.dev_tools_lab import generate_udev_rule, inspect_udev_rules_and_groups, list_mtp_mounts
from androfus.core.diagnostics_lab import read_io_errors_and_stats, read_smart_data, run_auto_device_diagnosis, run_stability_analysis
from androfus.core.disk_lab import list_supported_filesystems, wipe_free_space
from androfus.core.disks import BlockDevice, format_bytes, list_usb_disks
from androfus.core.image_tools import list_active_mounts, shrink_and_compress_image
from androfus.core.iso import compute_checksum, inspect_image
from androfus.core.kernel_lab import (
    build_usb_tree,
    list_usb_descriptors,
    read_recent_kernel_usb_logs,
    run_system_self_test,
)
from androfus.core.multiboot import (
    MULTIBOOT_CATEGORIES,
    copy_iso_to_multiboot,
    generate_grub_cfg,
    list_multiboot_isos,
    remove_multiboot_iso,
    validate_multiboot_iso,
)
from androfus.core.os_downloader import OS_CATALOG, download_iso
from androfus.core.partition_lab import inspect_disk_partitions
from androfus.core.privileged import run_privileged_helper
from androfus.core.recovery_lab import carve_recoverable_files, export_recovery_report, scan_lost_partitions
from androfus.core.reports_lab import collect_full_system_report, export_report
from androfus.core.script_lab import SCRIPT_PRESETS, run_script
from androfus.core.sector_lab import compare_binary_images, read_file_or_device_sectors
from androfus.core.security_lab import (
    apply_autorun_vaccine,
    authorize_vid_pid,
    block_vid_pid,
    check_autorun_vaccine,
    evaluate_connected_usb_policy,
    list_usb_hid_devices,
    list_usbguard_devices,
    quarantine_files,
    scan_usb_malware,
    scan_with_clamav,
    verify_image_gpg_signature,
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
    app_name = get_app_name()
    info_lines = [
        "",
        _c(GREEN, f"{app_name.upper()} FOR LINUX  (v{__version__})", enabled),
        _c(MINT, "────────────────────────────────────────────────────", enabled),
        _c(GREEN, f"Welcome to {app_name} — USB Engineering Suite!", enabled),
        _c(BRIGHT_GREEN, "Open-source Multi-USB Flasher, GRUB2/Ventoy MultiBoot,", enabled),
        _c(BRIGHT_GREEN, "GParted-style Partitioner, SMART, Vault Ultra & UART.", enabled),
        "",
        f"  {_c(GREEN, '•', enabled)} Launch Desktop GUI : {_c(BOLD, 'androfus', enabled)}",
        f"  {_c(GREEN, '•', enabled)} Full-Screen TUI    : {_c(BOLD, 'androfus --menu', enabled)}",
        f"  {_c(GREEN, '•', enabled)} Full Help Guide    : {_c(BOLD, 'androfus help', enabled)}",
        f"  {_c(GREEN, '•', enabled)} GitHub Repository  : {_c(MINT, HOMEPAGE, enabled)}",
        _c(DIM, "Protected by Polkit (pkexec) — OS & internal disks stay safe.", enabled),
    ]
    lines = [
        f"  {_c(GREEN, logo_line, enabled)}    {info_line}"
        for logo_line, info_line in zip(USB_LOGO_LINES, info_lines)
    ]
    return "\n".join(lines)


def render_full_help(color: bool | None = None) -> str:
    """Return the complete `androfus help` output documenting all 15 USB modules & CLI flags."""
    enabled = use_color(color)
    banner = render_welcome_banner(color=enabled)

    def sec(title: str) -> str:
        return _c(GREEN, f"══ {title} {'═' * max(2, 62 - len(title))}", enabled)

    def cmd(name: str, desc: str) -> str:
        return f"  {_c(BRIGHT_GREEN, f'{name:<34}', enabled)} {desc}"

    body = [
        "",
        sec("CLI & INTERACTIVE COMMANDS"),
        cmd("androfus", "Open the GTK4 / Libadwaita GUI (auto-opens TUI if headless)"),
        cmd("androfus --menu  (-m, menu)", "Full-screen cfdisk-style terminal UI (all 15 USB modules)"),
        cmd("androfus --plain-menu", "Line-based interactive terminal menu (for pipes / dumb TERM)"),
        cmd("androfus help    (-h, --help)", "Show this complete help guide and exit"),
        cmd("androfus welcome (--welcome)", "Display the green USB logo welcome banner"),
        cmd("androfus --list-usb", "List detected safe removable USB drives"),
        cmd("androfus --inspect <ISO>", "Detect OS family, Secure Boot, UEFI/Legacy & compression"),
        cmd("androfus --hash <FILE>", "Compute MD5 / SHA-256 / SHA-512 checksums"),
        cmd("androfus --compare <A> <B>", "Byte-by-byte binary image comparator"),
        cmd("androfus --report <OUT.{pdf,json,csv,txt}>", "Export complete 1-click USB/Hardware/Security report"),
        cmd("androfus --self-test", "Audit USB, FS, SMART, encryption & dev tool dependencies"),
        cmd("androfus --vault-encrypt <SRC> <DST.avlt>", "Encrypt file/folder exclusively with AndroVault Ultra"),
        cmd("androfus --vault-decrypt <SRC.avlt> <DIR>", "Decrypt an exclusive AndroVault .avlt container"),
        cmd("androfus --set-name <NAME>", "Customize application suite display name"),
        cmd("androfus --version", "Print the installed Androfus version"),
        "",
        sec("15 USB ENGINEERING MODULES"),
        f"  {_c(BOLD, '1-2. Grabación USB, Multi-USB & MultiBoot (GRUB2 + Ventoy)', enabled)}",
        "     - ISO/IMG/RAW/gzip/xz/zstd auto-decompress, Windows 10/11 (Split WIM + Bypass),",
        "       UEFI/BIOS/Secure Boot, Linux Live persistence, post-flash verify, simultaneous multi-USB.",
        f"  {_c(BOLD, '3-4. Gestor de Particiones (estilo GParted) & Formateo (12 FS)', enabled)}",
        "     - Create/delete/resize/copy partitions, label, UUID, GPT<->MBR convert, flags, mount;",
        "       FAT16/FAT32/exFAT/NTFS/ext2/ext3/ext4/Btrfs/XFS/F2FS/UDF/Swap, cluster & secure erase.",
        f"  {_c(BOLD, '5-8. Diagnóstico, Benchmarks (KDiskMark), Clonado y Recuperación', enabled)}",
        "     - Badblocks, Fake-USB test, SMART, thermals, I/O errors, stability, auto-diagnosis;",
        "       Seq/4K IOPS/latency/sustained curves; USB-to-USB, ddrescue .map, rsync, sfdisk backup;",
        "       Signature carving + preview, lost partitions, FS/GPT/MBR repair & recovery reports.",
        f"  {_c(BOLD, '9-12. Inspector USB, Monitorización, Seguridad, Vault Ultra & Avanzadas', enabled)}",
        "     - VID/PID, endpoints, drivers, USB tree, live R/W monitor & logs, Whitelist/Blacklist,",
        "       USBGuard, ClamAV, GPG, LUKS2, BadUSB guard, AndroVault Ultra, Hex LBA, Compare, Hashes.",
        f"  {_c(BOLD, '13-15. Serie UART, Herramientas Dev & Informes / Cola / Renombrado', enabled)}",
        "     - CH340/CP210x/FTDI/PL2303 framing + log export, ADB/Fastboot/APK, MTP, HID, udev;",
        "       1-click PDF/JSON/CSV/TXT reports, task queue & customizable application branding.",
        "",
        sec("SAFETY & SYSTEM PROTECTION"),
        "  • Privileged block operations run inside /usr/libexec/androfus-helper via Polkit (pkexec).",
        "  • OS disks hosting /, /boot, /home, or internal SATA/NVMe are strictly blocked.",
        "  • Optional packs: sudo apt install smartmontools cryptsetup rsync gdisk btrfs-progs",
        "                    xfsprogs f2fs-tools udftools clamav usbguard gddrescue testdisk",
        f"  • GitHub: {_c(MINT, HOMEPAGE, enabled)}",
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
    """Categorized interactive terminal menu session exposing all 15 Androfus USB modules."""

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
        width = 72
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
        app_name = get_app_name()
        self.write("")
        mini_usb = (
            "   ▄████▄   ",
            "  ▄██████▄  ",
            "  ██▀ ▀███  ",
            "  ▀██████▀  ",
        )
        header_info = [
            _c(GREEN, f"{app_name.upper()} TERMINAL MENU  •  v{__version__}", self._color),
            _c(BRIGHT_GREEN, "15-Module Linux USB Engineering Suite", self._color),
            _c(DIM, f"Detected: {len(usbs)} removable USB drive(s)  |  {serials} UART port(s)", self._color),
            _c(DIM, "Type 'h' for help, 'g' for Desktop GUI, or '0' to exit.", self._color),
        ]
        for u_line, h_line in zip(mini_usb, header_info):
            self.write(f"  {_c(GREEN, u_line, self._color)}  {h_line}")

        self._print_box(
            "MAIN CATEGORIES [1-6]",
            [
                ("1", "Grabación USB & MultiBoot (ISO/Multi-USB, Win11, GRUB2/Ventoy)"),
                ("2", "Particiones & Formateo (Estilo GParted, 12 FS, Clúster, Wipe)"),
                ("3", "Diagnóstico, Benchmarks, Clonado y Recuperación"),
                ("4", "Inspector USB, Monitor, AndroVault Ultra, LUKS2 & Seguridad"),
                ("5", "Almacenamiento Avanzado (Hex LBA, Comparador, Hash, Limpieza)"),
                ("6", "Serie UART, DevTools (ADB/MTP/udev), Informes y Nombre App"),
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
            "diag": self._dispatch_diag,
            "security": self._dispatch_security,
            "storage": self._dispatch_storage,
            "devmgmt": self._dispatch_devmgmt,
        }
        handler = dispatch.get(category)
        if handler is None:
            raise ValueError(f"Unknown tool category: {category}")
        handler(sub)

    # ---- 1. Grabación USB & MultiBoot ----
    def _menu_boot(self) -> None:
        self._print_box(
            "1. GRABACIÓN USB & MULTIBOOT",
            [
                ("1", "Grabador ISO/IMG/RAW (Auto-descompresión, Multi-USB, Persistencia)"),
                ("2", "Instalador Windows 10/11 (WIM Split >4 GiB + Bypass Win11)"),
                ("3", "MultiBoot Studio (GRUB2 & Ventoy + Categorías + Persistencia)"),
                ("4", "Descargador Oficial de Distros Linux (Debian/Ubuntu/Fedora/Arch…)"),
                ("5", "Inspeccionar imagen ISO/IMG (SO, UEFI/Legacy/Secure Boot, ETA)"),
                ("0", "Volver"),
            ],
        )
        sub = self.ask("Select tool")
        if sub != "0" and sub:
            self._dispatch_boot(sub)

    def _dispatch_boot(self, sub: str) -> None:
        if sub == "1":
            iso = self.ask("Ruta ISO / IMG / RAW (.gz/.xz/.zst/.zip)")
            if not iso:
                return
            multi = self.ask_yes_no("¿Grabar en MÚLTIPLES USBs a la vez?", default=False)
            if multi:
                devices = self._print_usb_table()
                raw = self.ask("Números USB separados por coma (ej: 1,2) o 'd' para dry-run")
                if raw.lower() in {"d", "dry"}:
                    self._run_helper(["flash-multi", "--iso", iso, "--devices", "/dev/sdX", "/dev/sdY", "--dry-run"])
                    return
                picks = [devices[int(x.strip()) - 1].path for x in raw.split(",") if x.strip().isdigit() and 0 < int(x.strip()) <= len(devices)]
                if picks:
                    args = ["flash-multi", "--iso", iso, "--devices", *picks]
                    if self.ask_yes_no("¿Verificar SHA-256 tras grabar?", default=True):
                        args.append("--verify")
                    self._run_helper(args)
                return
            dev, dry = self._pick_target_usb()
            if not dev:
                return
            args = ["flash-raw", "--iso", iso, "--device", dev]
            if self.ask_yes_no("¿Verificar SHA-256 tras grabar?", default=True):
                args.append("--verify")
            if dry:
                args.append("--dry-run")
            if self._run_helper(args) and self.ask_yes_no("¿Añadir partición casper-rw (Linux Live persistente)?", default=False):
                sz = self.ask("Tamaño persistencia en MiB", "1024")
                pargs = ["linux-persistence", "--device", dev, "--size-mb", sz]
                if dry:
                    pargs.append("--dry-run")
                self._run_helper(pargs)
        elif sub == "2":
            iso = self.ask("Ruta ISO de Windows 10/11")
            if not iso:
                return
            dev, dry = self._pick_target_usb()
            if not dev:
                return
            scheme = self.ask("Esquema de partición (gpt/mbr)", "gpt").lower()
            bypass = self.ask_yes_no("¿Aplicar bypass TPM/RAM/SecureBoot Win11?", default=True)
            args = ["flash-windows", "--iso", iso, "--device", dev, "--scheme", scheme]
            if not bypass:
                args.append("--no-bypass")
            if dry:
                args.append("--dry-run")
            self._run_helper(args)
        elif sub == "3":
            self.write("  a) Crear USB MultiBoot GRUB2   b) Instalar Ventoy   c) Listar/Copiar/Validar ISO   d) grub.cfg")
            op = self.ask("Sub-opción", "c").lower()
            if op == "a":
                dev, dry = self._pick_target_usb()
                if dev:
                    fs = self.ask("FS datos (exfat/fat32/ext4)", "exfat")
                    title = self.ask("Título menú", "Androfus MultiBoot Studio")
                    args = ["create-multiboot", "--device", dev, "--fs", fs, "--menu-title", title]
                    if dry:
                        args.append("--dry-run")
                    self._run_helper(args)
            elif op == "b":
                dev, dry = self._pick_target_usb()
                if dev:
                    args = ["multiboot-ventoy", "--device", dev] + (["--dry-run"] if dry else [])
                    self._run_helper(args)
            elif op == "c":
                mp = self.ask("Punto de montaje USB MultiBoot")
                if not mp:
                    return
                for rel_name, sz in list_multiboot_isos(mp):
                    self.write(f"  • {rel_name} ({format_bytes(sz)})")
                if self.ask_yes_no("¿Importar una ISO?", default=False):
                    iso_src = self.ask("Ruta ISO")
                    cat = self.ask(f"Categoría {MULTIBOOT_CATEGORIES}", "Linux Live")
                    ok, msg = validate_multiboot_iso(iso_src)
                    self.write(f"  Validación: {msg}")
                    if ok:
                        dst = copy_iso_to_multiboot(iso_src, mp, category=cat)
                        self.write(_c(GREEN, f"[OK] Copiada a {dst}", self._color))
                elif self.ask_yes_no("¿Eliminar una ISO?", default=False):
                    rm_name = self.ask("Nombre exacto archivo ISO")
                    self.write("Eliminada" if remove_multiboot_iso(mp, rm_name) else "No encontrada")
            elif op == "d":
                self.write(generate_grub_cfg(menu_title=f"{get_app_name()} MultiBoot Studio"))
        elif sub == "4":
            for i, e in enumerate(OS_CATALOG, start=1):
                self.write(f"  {i:>2}. {e.name} [{e.category}] — {e.version} ({e.size_hint})")
            pick = self.ask("Número de distro (vacío para cancelar)")
            if pick.isdigit() and 1 <= int(pick) <= len(OS_CATALOG):
                entry = OS_CATALOG[int(pick) - 1]
                out = self.ask("Carpeta descarga", os.path.expanduser("~/Downloads"))
                path = download_iso(entry, out, progress_cb=lambda p, m, s: self.write(render_progress_bar(p, m, s, color=self._color)))
                self.write(_c(GREEN, f"[OK] Guardada en {path}", self._color))
        elif sub == "5":
            path = self.ask("Ruta imagen ISO/IMG/RAW")
            if path:
                info = inspect_image(path)
                for k, v in info.__dict__.items():
                    self.write(f"  {k:<18}: {v}")

    # ---- 2. Particiones & Formateo ----
    def _menu_disks(self) -> None:
        self._print_box(
            "2. PARTICIONES & FORMATEO (12 FS)",
            [
                ("1", "Listar unidades USB seguras detectadas"),
                ("2", "Formateador USB (FAT16/FAT32/exFAT/NTFS/EXT2-4/Btrfs/XFS/F2FS/UDF/Swap)"),
                ("3", "Borrado Seguro USB (Zero / CSPRNG / DoD-3 / TRIM)"),
                ("4", "Gestor de Particiones (GPT/MBR, Crear, Redimensionar, Etiqueta, UUID, Flags)"),
                ("5", "Convertir tabla GPT <-> MBR o copiar partición"),
                ("0", "Volver"),
            ],
        )
        sub = self.ask("Select tool")
        if sub != "0" and sub:
            self._dispatch_disks(sub)

    def _dispatch_disks(self, sub: str) -> None:
        if sub == "1":
            self._print_usb_table()
        elif sub == "2":
            for f in list_supported_filesystems():
                self.write(f"  • {f['id']:<7} ({'OK' if f['available'] else 'falta ' + str(f['pkg'])})")
            dev, dry = self._pick_target_usb()
            if not dev:
                return
            fs = self.ask("Sistema de archivos", "exfat").lower()
            scheme = self.ask("Tabla (gpt/mbr)", "gpt").lower()
            label = self.ask("Etiqueta", "ANDROFUS")
            cluster = self.ask("Tamaño clúster (auto/4K/16K/32K/64K)", "auto")
            full = self.ask_yes_no("¿Sobrescritura completa inicial?", default=False)
            args = ["format", "--device", dev, "--fs", fs, "--scheme", scheme, "--label", label, "--cluster", cluster]
            if full:
                args.append("--full-wipe")
            if dry:
                args.append("--dry-run")
            self._run_helper(args)
        elif sub == "3":
            if self.ask_yes_no("¿Triturar solo espacio libre de USB ya montado?", default=False):
                mp = self.ask("Punto de montaje")
                if mp:
                    self.write(str(wipe_free_space(mp)))
                return
            dev, dry = self._pick_target_usb()
            if dev:
                mode = self.ask("Modo (zero/random/dod3/trim)", "zero")
                self._run_helper(["secure-wipe", "--device", dev, "--mode", mode] + (["--dry-run"] if dry else []))
        elif sub == "4":
            self.write("  a) Ver mapa   b) Crear tabla   c) Crear part   d) Redim   e) Etiqueta   f) UUID   g) Flag   h) Borrar")
            op = self.ask("Acción", "a").lower()
            if op == "a":
                devs = self._print_usb_table()
                c = self.ask("Número USB", "1")
                if c.isdigit() and 1 <= int(c) <= len(devs):
                    rep = inspect_disk_partitions(devs[int(c) - 1].path)
                    self.write(f"Tabla: {rep.table_type} | Dispositivo: {rep.device}")
                    for seg in rep.segments:
                        kind_txt = "FREE" if seg.is_free else seg.fstype
                        self.write(f"  {seg.path:<14} {kind_txt:<12} {format_bytes(seg.size_bytes):>10}  {seg.label} {seg.flags}")
                    self.write(rep.raw_summary)
            else:
                dev, dry = self._pick_target_usb()
                if not dev:
                    return
                extra = ["--dry-run"] if dry else []
                if op == "b":
                    self._run_helper(["partition-table", "--device", dev, "--scheme", self.ask("gpt/mbr", "gpt"), *extra])
                elif op == "c":
                    self._run_helper(["partition-add", "--device", dev, "--fs", self.ask("FS", "exfat"), "--start", self.ask("Inicio", "1MiB"), "--end", self.ask("Fin", "100%"), *extra])
                elif op == "d":
                    self._run_helper(["partition-resize", "--device", dev, "--number", self.ask("Nº partición", "1"), "--new-end", self.ask("Nuevo fin (ej: 50%)", "50%"), *extra])
                elif op == "e":
                    self._run_helper(["partition-label", "--device", dev, "--number", self.ask("Nº", "1"), "--label", self.ask("Etiqueta", "USB"), *extra])
                elif op == "f":
                    self._run_helper(["partition-uuid", "--device", dev, "--number", self.ask("Nº", "1"), "--uuid", self.ask("UUID (vacío=auto)", ""), *extra])
                elif op == "g":
                    self._run_helper(["partition-flag", "--device", dev, "--number", self.ask("Nº", "1"), "--flag", self.ask("Flag (boot/esp/msftdata)", "boot"), *extra])
                elif op == "h":
                    self._run_helper(["partition-delete", "--device", dev, "--number", self.ask("Nº", "1"), *extra])
        elif sub == "5":
            op = self.ask("a) Convertir GPT <-> MBR   b) Copiar partición", "a").lower()
            dev, dry = self._pick_target_usb()
            if not dev:
                return
            extra = ["--dry-run"] if dry else []
            if op == "a":
                self._run_helper(["partition-convert", "--device", dev, "--target", self.ask("Destino (gpt/mbr)", "gpt"), *extra])
            else:
                src_n = self.ask("Nº partición origen", "1")
                dst_d, dry2 = self._pick_target_usb()
                if dst_d:
                    self._run_helper(["partition-copy", "--src-device", dev, "--src-num", src_n, "--dst-device", dst_d, "--dst-num", self.ask("Nº destino", "1"), *(["--dry-run"] if (dry or dry2) else [])])

    # ---- 3. Diagnóstico, Benchmarks, Clonado & Recuperación ----
    def _menu_diag(self) -> None:
        self._print_box(
            "3. DIAGNÓSTICO, BENCHMARKS, CLONADO Y RECUPERACIÓN",
            [
                ("1", "Autodiagnóstico SMART, temperatura, errores E/S y estabilidad"),
                ("2", "Escaneo de bloques defectuosos y detector USB capacidad falsa"),
                ("3", "Benchmark completo (Seq R/W, 4K IOPS, Latencia, Comparador)"),
                ("4", "Clonado USB-to-USB, Imagen 1:1, Rescate (.map) y Rsync incremental"),
                ("5", "Copia / Restauración de tablas de particiones (sfdisk)"),
                ("6", "Recuperación y Reparación (Carving, Particiones perdidas, FS/GPT/MBR)"),
                ("0", "Volver"),
            ],
        )
        sub = self.ask("Select tool")
        if sub != "0" and sub:
            self._dispatch_diag(sub)

    def _dispatch_diag(self, sub: str) -> None:
        if sub == "1":
            devs = self._print_usb_table()
            if not devs:
                return
            idx = self.ask("Número USB", "1")
            dev = devs[int(idx) - 1] if idx.isdigit() and 1 <= int(idx) <= len(devs) else devs[0]
            diag = run_auto_device_diagnosis(dev.path)
            smart_t = read_smart_data(dev.path).get("temperature_c")
            self.write(f"Estado: {diag['overall']} | Temp SMART: {smart_t} | Issues: {diag['issues']}")
            io_stats = read_io_errors_and_stats(dev.name)
            self.write(f"Stats E/S: {io_stats}")
            if dev.active_mountpoints:
                self.write(f"Estabilidad: {run_stability_analysis(dev.active_mountpoints[0], samples=4)}")
        elif sub == "2":
            op = self.ask("a) Bad-sectors read scan   b) Fake-capacity wraparound test", "a").lower()
            if op == "a":
                dev, dry = self._pick_target_usb()
                if dev:
                    self._run_helper(["scan-badblocks", "--device", dev, "--max-mb", self.ask("Límite MiB (0=todo)", "256"), *(["--dry-run"] if dry else [])])
            else:
                mp = self.ask("Carpeta USB montada")
                if mp:
                    self.write(str(run_fake_capacity_test(mp, size_mb=int(self.ask("MiB prueba", "32")))))
        elif sub == "3":
            op = self.ask("a) Ejecutar suite KDiskMark   b) Historial/Comparar", "a").lower()
            if op == "a":
                mp = self.ask("Carpeta USB montada")
                if mp:
                    res = run_full_benchmark_suite(mp, size_mb=int(self.ask("Tamaño MiB", "32")))
                    self.write(f"Seq R={res.seq_read_mb_s} MiB/s W={res.seq_write_mb_s} MiB/s | 4K IOPS R={res.rnd4k_read_iops} W={res.rnd4k_write_iops} | Lat={res.avg_latency_ms} ms")
            else:
                hist = load_benchmark_history()
                for i, h in enumerate(hist[:8]):
                    self.write(f"  {i}. {h.get('timestamp')} {h.get('target')} SeqR={h.get('seq_read_mb_s')} W={h.get('seq_write_mb_s')}")
                if len(hist) >= 2:
                    self.write(str(compare_benchmarks(hist[0], hist[1])))
        elif sub == "4":
            self.write("  a) USB -> USB   b) USB -> .img   c) Rescate reanudable (.map)   d) Backup rsync")
            op = self.ask("Modo", "b").lower()
            if op == "a":
                s, dry = self._pick_target_usb()
                d, dry2 = self._pick_target_usb()
                if s and d:
                    self._run_helper(["clone-usb-to-usb", "--src", s, "--dst", d, "--verify", *(["--dry-run"] if (dry or dry2) else [])])
            elif op == "b":
                dev, dry = self._pick_target_usb()
                if dev:
                    self._run_helper(["clone-to-img", "--device", dev, "--output", self.ask("Archivo .img salida", "/tmp/usb_backup.img"), *(["--dry-run"] if dry else [])])
            elif op == "c":
                s, dry = self._pick_target_usb()
                if s:
                    dst = self.ask("Imagen destino", "/tmp/rescue.img")
                    self._run_helper(["clone-rescue", "--src", s, "--dst", dst, "--map", dst + ".map", *(["--dry-run"] if dry else [])])
            else:
                src = self.ask("Carpeta origen")
                dst = self.ask("Carpeta destino USB")
                if src and dst:
                    from androfus.core.backup_lab import incremental_file_backup
                    self.write(str(incremental_file_backup(src, dst)))
        elif sub == "5":
            op = self.ask("a) Exportar tabla (sfdisk)   b) Restaurar tabla", "a").lower()
            dev, dry = self._pick_target_usb()
            if not dev:
                return
            path = self.ask("Archivo .sfdisk", "/tmp/ptable.sfdisk")
            cmd_name = "backup-ptable" if op == "a" else "restore-ptable"
            flag = "--output" if op == "a" else "--input"
            self._run_helper([cmd_name, "--device", dev, flag, path, *(["--dry-run"] if dry else [])])
        elif sub == "6":
            self.write("  a) Carving por firmas (en imagen/carpeta)   b) Particiones perdidas   c) Reparar FS/GPT/MBR")
            op = self.ask("Acción", "a").lower()
            if op == "a":
                src = self.ask("Archivo imagen .img/.dd")
                out = self.ask("Carpeta destino recuperación", "/tmp/androfus_carved")
                if src:
                    hits = carve_recoverable_files(src, output_dir=out)
                    self.write(f"Recuperados: {len(hits)} archivos")
                    export_recovery_report(hits, [], os.path.join(out, "recovery_report.txt"))
            elif op == "b":
                src = self.ask("Imagen o disco")
                if src:
                    parts = scan_lost_partitions(src)
                    if not parts:
                        self.write("No lost partition signatures found.")
                    for p in parts:
                        self.write(f"  LBA {p['lba']} (0x{int(p['offset']):X}): {p['type']}")
            else:
                subop = self.ask("Reparar (fs/gpt/mbr)", "fs").lower()
                dev, dry = self._pick_target_usb()
                if dev:
                    extra = ["--dry-run"] if dry else []
                    if subop == "fs":
                        self._run_helper(["repair-fs", "--device", dev, "--number", self.ask("Nº partición", "1"), *extra])
                    elif subop == "gpt":
                        self._run_helper(["repair-gpt", "--device", dev, *extra])
                    else:
                        self._run_helper(["repair-mbr", "--device", dev, *extra])

    # ---- 4. Inspector USB, Monitorización, Seguridad, Vault Ultra & LUKS2 ----
    def _menu_security(self) -> None:
        self._print_box(
            "4. INSPECTOR USB, MONITOR, VAULT ULTRA, LUKS2 & SEGURIDAD",
            [
                ("1", "Inspector USB (VID/PID, Endpoints, Driver, Árbol USB)"),
                ("2", "Monitorización Kernel USB (dmesg) y Tráfico R/W en vivo"),
                ("3", "AndroVault Ultra (.avlt exclusivo Androfus) Cifrar / Descifrar"),
                ("4", "Volúmenes Cifrados LUKS2 (Formatear / Abrir / Cerrar)"),
                ("5", "Política USB (Autorizados/Bloqueados), USBGuard, ClamAV & GPG"),
                ("6", "Vacuna Autorun, Malware USB, BadUSB HID, Montaje RO & Wi-Fi"),
                ("0", "Volver"),
            ],
        )
        sub = self.ask("Select tool")
        if sub != "0" and sub:
            self._dispatch_security(sub)

    def _dispatch_security(self, sub: str) -> None:
        if sub == "1":
            for d in list_usb_descriptors():
                self.write(f"• {d.sys_name} [{d.vid_pid}] {d.manufacturer} {d.product} | USB {d.usb_version} {d.speed_mbps}Mbps | {d.max_power} | drv={d.driver} | ser={d.serial}")
            self.write("\n" + build_usb_tree())
        elif sub == "2":
            self.write("\n".join(read_recent_kernel_usb_logs(limit=40)))
            for dev in self._safe_usb_list():
                st = read_io_errors_and_stats(dev.name)
                if st.get("available"):
                    self.write(f"  {dev.path}: reads={st.get('reads', 0)} writes={st.get('writes', 0)} io_errors={st.get('io_errors', 0)}")
        elif sub == "3":
            mode = self.ask("e) Cifrar exclusivo (.avlt)   d) Descifrar (.avlt)", "e").lower()
            if mode == "e":
                src = self.ask("Archivo o carpeta origen")
                dst = self.ask("Salida .avlt", src + ".avlt" if src else "")
                pwd = self.ask("Contraseña maestra")
                if src and dst and pwd:
                    self.write(str(encrypt_to_vault(src, dst, pwd)))
            else:
                avlt = self.ask("Archivo .avlt")
                out = self.ask("Carpeta destino", "/tmp/vault_restored")
                pwd = self.ask("Contraseña maestra")
                if avlt and pwd:
                    self.write(str(decrypt_from_vault(avlt, out, pwd)))
        elif sub == "4":
            act = self.ask("a) luksFormat   b) luksOpen   c) luksClose", "a").lower()
            if act == "c":
                self._run_helper(["luks-close", "--mapper", self.ask("Mapper", "androfus_luks")])
                return
            dev, dry = self._pick_target_usb()
            if not dev:
                return
            num = self.ask("Nº partición", "1")
            pwd = self.ask("Contraseña LUKS2")
            extra = ["--dry-run"] if dry else []
            if act == "a":
                self._run_helper(["luks-format", "--device", dev, "--number", num, "--fs", self.ask("FS (ext4/exfat/fat32)", "ext4"), "--passphrase", pwd, *extra])
            else:
                self._run_helper(["luks-open", "--device", dev, "--number", num, "--mapper", self.ask("Mapper", "androfus_luks"), "--passphrase", pwd, *extra])
        elif sub == "5":
            self.write("  a) Evaluar USBs  b) Autorizar VID:PID  c) Bloquear VID:PID  d) USBGuard  e) ClamAV  f) GPG")
            op = self.ask("Acción", "a").lower()
            if op == "a":
                for p in evaluate_connected_usb_policy():
                    self.write(f"  [{p['status']}] {p['vid_pid']} {p['product']}")
            elif op == "b":
                self.write(str(authorize_vid_pid(self.ask("VID:PID"))))
            elif op == "c":
                self.write(str(block_vid_pid(self.ask("VID:PID"))))
            elif op == "d":
                self.write(list_usbguard_devices()[1])
            elif op == "e":
                self.write(scan_with_clamav(self.ask("Carpeta a escanear"))[1])
            elif op == "f":
                self.write(verify_image_gpg_signature(self.ask("Imagen"), self.ask("Firma .sig/.asc"))[1])
        elif sub == "6":
            self.write("  a) HID BadUSB  b) Vacuna/Malware USB  c) Montar Solo Lectura  d) Servidor Wi-Fi")
            op = self.ask("Acción", "a").lower()
            if op == "a":
                for h in list_usb_hid_devices():
                    self.write(f"• {h.sys_name} [{h.vid_pid}] {h.manufacturer} {h.product} — {h.interface_info}")
            elif op == "b":
                mp = self.ask("Carpeta USB")
                if mp:
                    self.write(f"Vacuna: {check_autorun_vaccine(mp)}")
                    if self.ask_yes_no("¿Aplicar vacuna autorun.inf/?", default=True):
                        self.write(str(apply_autorun_vaccine(mp)))
                    findings = scan_usb_malware(mp)
                    for f in findings:
                        self.write(f"  [{f.severity}] {f.reason}: {f.path}")
                    if findings and self.ask_yes_no("¿Mover a cuarentena?", default=False):
                        self.write(str(quarantine_files(mp, [f.path for f in findings])))
            elif op == "c":
                src = self.ask("Imagen o /dev/sdX1")
                mp = self.ask("Punto montaje RO", "/mnt/androfus_ro")
                if src:
                    self._run_helper(["mount-ro", "--source", src, "--mountpoint", mp, *(["--loop"] if os.path.isfile(src) else [])])
                for m in list_active_mounts():
                    self.write(f"  {m.source} -> {m.target}")
            elif op == "d":
                folder = self.ask("Carpeta a compartir")
                if folder:
                    srv = WifiUsbServer(folder, port=int(self.ask("Puerto", "8080")), pin=self.ask("PIN opcional", ""))
                    srv.start()
                    self.write(f"Sirviendo en {srv.url}")
                    self.ask("Pulsa Enter para detener")
                    srv.stop()

    # ---- 5. Herramientas Avanzadas de Almacenamiento ----
    def _menu_storage(self) -> None:
        self._print_box(
            "5. ALMACENAMIENTO AVANZADO Y LIMPIEZA",
            [
                ("1", "Visor Hexadecimal LBA y Comparador Binario de Imágenes"),
                ("2", "Generador / Verificador de Hashes (MD5 / SHA-256 / SHA-512)"),
                ("3", "Compresor / Recortador de Imágenes (.zst / .xz / .gz / trim)"),
                ("4", "Analizador de Espacio y Buscador de Duplicados SHA-256"),
                ("5", "Limpiador de Basura USB y Renombrador Seguro por Lotes"),
                ("0", "Volver"),
            ],
        )
        sub = self.ask("Select tool")
        if sub != "0" and sub:
            self._dispatch_storage(sub)

    def _dispatch_storage(self, sub: str) -> None:
        if sub == "1":
            if self.ask_yes_no("¿Comparar dos archivos byte a byte?", default=False):
                a, b = self.ask("Archivo A"), self.ask("Archivo B")
                if a and b:
                    self.write(str(compare_binary_images(a, b)))
            else:
                src = self.ask("Ruta archivo/disco")
                if src:
                    res = read_file_or_device_sectors(src, lba=int(self.ask("LBA", "0")), count=int(self.ask("Sectores", "1")))
                    self.write(f"Firmas: {res.signatures}\n{res.hex_dump}")
        elif sub == "2":
            p = self.ask("Ruta archivo")
            if p:
                for alg in ("md5", "sha256", "sha512"):
                    self.write(f"  {alg.upper():<7}: {compute_checksum(p, alg)}")
        elif sub == "3":
            src = self.ask("Imagen origen")
            if src:
                m = self.ask("Método (zstd/xz/gzip/trim)", "zstd")
                dst = self.ask("Destino", f"{src}.{m}")
                self.write(str(shrink_and_compress_image(src, dst, method=m)))
        elif sub == "4":
            folder = self.ask("Carpeta o USB montado")
            if folder:
                rep = analyze_storage(folder)
                self.write(f"Total: {format_bytes(rep.total_bytes)} | Archivos: {rep.file_count}")
                groups, reclaim = find_duplicates(folder)
                self.write(f"Grupos duplicados: {len(groups)} | Recuperable: {format_bytes(reclaim)}")
        elif sub == "5":
            folder = self.ask("Carpeta o USB montado")
            if not folder:
                return
            if self.ask_yes_no("¿Buscar basura (.DS_Store/Thumbs.db)?", default=True):
                junk = scan_usb_junk(folder)
                self.write(f"Basura detectada: {len(junk)}")
                if junk and self.ask_yes_no("¿Eliminar?", default=False):
                    self.write(str(clean_usb_junk([p for p, _ in junk])))
            if self.ask_yes_no("¿Renombrar archivos por lotes?", default=False):
                plan = preview_batch_rename(folder, prefix=self.ask("Prefijo", ""), suffix=self.ask("Sufijo", ""), number_seq=True)
                self.write(f"Propuestos: {len(plan)}")
                if plan and self.ask_yes_no("¿Aplicar?", default=False):
                    self.write(str(apply_batch_rename(plan)))

    # ---- 6. Serie UART, DevTools, Informes & Branding ----
    def _menu_devmgmt(self) -> None:
        self._print_box(
            "6. SERIE UART, DEVTOOLS, INFORMES Y GESTIÓN",
            [
                ("1", "Detectar Puertos Serie UART (CH340 / CP210x / FTDI / PL2303)"),
                ("2", "Dispositivos ADB/Fastboot, Extractor APK, MTP y Reglas udev"),
                ("3", "Exportar Informe Completo (PDF / JSON / CSV / TXT)"),
                ("4", "System Self-Test USB y Auditoría de Dependencias"),
                ("5", "Ejecutor de Scripts Bash Seguros"),
                ("6", "Cambiar Nombre de la Aplicación (Branding)"),
                ("0", "Volver"),
            ],
        )
        sub = self.ask("Select tool")
        if sub != "0" and sub:
            self._dispatch_devmgmt(sub)

    def _dispatch_devmgmt(self, sub: str) -> None:
        if sub == "1":
            ports = list_serial_ports()
            if not ports:
                self.write("Sin puertos UART USB detectados (/dev/ttyUSB*, /dev/ttyACM*).")
            for p in ports:
                self.write(f"• {p.display_name}")
        elif sub == "2":
            devs, _ = list_android_devices()
            for d in devs:
                self.write(f"• {d.display_name}")
            for m in list_mtp_mounts():
                self.write(f"• MTP: {m['name']} -> {m['uri']}")
            ud = inspect_udev_rules_and_groups()
            self.write(f"Usuario: {ud['user']} | Grupos: {ud['groups']}")
            if self.ask_yes_no("¿Ejecutar comando ADB / Fastboot / APK / Regla udev?", default=False):
                op = self.ask("a) ADB  b) Fastboot  c) Pull APK  d) Regla udev", "a").lower()
                if op == "a":
                    self.write(run_adb_command(None, self.ask("Args ADB", "shell getprop ro.product.model").split())[1])
                elif op == "b":
                    self.write(run_fastboot_command(None, self.ask("Args Fastboot", "getvar product").split())[1])
                elif op == "c":
                    pkgs, _ = list_installed_packages(None)
                    self.write("\n".join(pkgs[:20]))
                    pkg = self.ask("Paquete")
                    if pkg:
                        self.write(extract_apk(None, pkg, self.ask("Destino", "."))[1])
                else:
                    self.write(generate_udev_rule(self.ask("VID (ej 18d1)"), self.ask("PID (ej 4ee7)")))
        elif sub == "3":
            out = self.ask("Ruta salida (.pdf/.json/.csv/.txt)", "/tmp/androfus_report.pdf")
            rep = collect_full_system_report()
            self.write(_c(GREEN, f"[OK] Informe guardado en {export_report(rep, out)}", self._color))
        elif sub == "4":
            for c in run_system_self_test():
                self.write(f"  [{c.status:<4}] {c.category:<12} {c.name:<18} {c.detail}")
        elif sub == "5":
            for i, p in enumerate(SCRIPT_PRESETS, start=1):
                self.write(f"  {i}. {p.title}")
            pick = self.ask("Preset # o 'c' para bash propio", "1")
            code = SCRIPT_PRESETS[int(pick) - 1].code if pick.isdigit() and 1 <= int(pick) <= len(SCRIPT_PRESETS) else self.ask("Comando bash")
            if code:
                rc, _ = run_script(code, on_line=lambda ln: self.write(f"  {ln}"))
                self.write(f"[exit={rc}]")
        elif sub == "6":
            cur = get_app_name()
            new_name = self.ask(f"Nuevo nombre de la aplicación (actual: {cur})", cur)
            saved = set_app_name(new_name)
            self.write(_c(GREEN, f"[OK] Suite renombrada a: {saved}", self._color))

    def run(self) -> int:
        while True:
            self._print_header_and_menu()
            try:
                choice = self.ask("Select category [1-6, g, h, 0]").lower()
            except (KeyboardInterrupt, EOFError):
                self.write("\nBye!")
                return 0

            if choice in {"0", "q", "quit", "exit"}:
                self.write(_c(MINT, "Goodbye from Androfus!", self._color))
                return 0
            if choice == "h":
                self.write(render_full_help(color=self._color))
            elif choice == "g":
                from androfus.ui.window import run_gui

                return run_gui(["androfus"])
            elif choice == "1":
                self._menu_boot()
            elif choice == "2":
                self._menu_disks()
            elif choice == "3":
                self._menu_diag()
            elif choice == "4":
                self._menu_security()
            elif choice == "5":
                self._menu_storage()
            elif choice == "6":
                self._menu_devmgmt()
            else:
                self.write(_c(AMBER, f"Unknown option: {choice}. Try 1-6, g, h or 0.", self._color))


def run_interactive_menu(
    input_fn: Callable[[str], str] = input,
    output: TextIO = sys.stdout,
) -> int:
    """Launch the line-based interactive terminal menu (fallback for dumb terminals / tests)."""
    menu = _TerminalMenu(input_fn=input_fn, output=output)
    return menu.run()
