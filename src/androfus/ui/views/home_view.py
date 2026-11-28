"""Central tool registry + Obsidian Emerald Home Dashboard view."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402

from androfus import __version__  # noqa: E402
from androfus.core.disks import list_usb_disks  # noqa: E402
from androfus.core.kernel_lab import list_usb_descriptors  # noqa: E402
from androfus.core.serial_lab import list_serial_ports  # noqa: E402


@dataclass(frozen=True)
class ToolEntry:
    page_id: str
    category: str
    title: str
    subtitle: str
    icon_name: str
    keywords: str = ""


TOOL_REGISTRY: tuple[ToolEntry, ...] = (
    ToolEntry("home", "Principal", "Inicio / Dashboard", "Panel general y lanzador rápido", "view-grid-symbolic", "dashboard home"),
    # Arranque e Imágenes
    ToolEntry("iso", "Arranque e Imágenes", "Grabador ISO a USB", "RAW DD Linux/Rescate y Windows 10/11 UEFI/BIOS + Bypass", "media-optical-symbolic", "rufus windows iso dd flash"),
    ToolEntry("multiboot", "Arranque e Imágenes", "Androy MultiBoot Studio", "Múltiples ISOs en un USB con GRUB2 UEFI + BIOS", "drive-multidisk-symbolic", "ventoy grub multiboot"),
    ToolEntry("os_dl", "Arranque e Imágenes", "Descargador de ISOs", "Catálogo oficial Debian, Ubuntu, Fedora, Arch, Kali, Tails, Clonezilla", "folder-download-symbolic", "download iso linux distro"),
    ToolEntry("vm_box", "Arranque e Imágenes", "AndroBox VM (QEMU/KVM)", "Arranca ISOs o USBs en máquina virtual antes de reiniciar", "computer-symbolic", "qemu kvm virtual machine"),
    ToolEntry("mounter", "Arranque e Imágenes", "Ghost Mounter & Shrinker", "Montaje forense solo lectura y compresión zstd/xz/trim", "drive-optical-symbolic", "mount ghost shrink compress img"),
    # Discos y Forense
    ToolEntry("disklab", "Discos y Forense", "Formateador, Hash y Clon 1:1", "FAT32/exFAT/NTFS/ext4, SHA-256/512/MD5, Bad Sectors, IMG", "drive-harddisk-usb-symbolic", "format hash sha256 md5 clone"),
    ToolEntry("partitions", "Discos y Forense", "Particionador de Discos", "Tabla GPT/MBR, crear/eliminar particiones y validar FS", "view-list-symbolic", "partition parted gpt mbr"),
    ToolEntry("sectors", "Discos y Forense", "Visor Hex de Sectores", "LBA hexadecimal + decodificador MBR/GPT/FAT/NTFS/ext4/ISO9660", "accessories-text-editor-symbolic", "hex sector lba mbr gpt"),
    ToolEntry("benchmark", "Discos y Forense", "Benchmark & Detector USB Falso", "Velocidad R/W secuencial real y test anti-falsificación", "speedometer-symbolic", "benchmark speed fake usb capacity"),
    ToolEntry("wiper", "Discos y Forense", "Borrado Seguro (Data Wiper)", "Ceros, aleatorio, DoD 3-pasadas y limpieza de espacio libre", "edit-clear-all-symbolic", "wipe shred dod zero"),
    # Utilidades de Almacenamiento
    ToolEntry("analyzer", "Almacenamiento", "Analizador de Almacenamiento", "Desglose por categorías, carpetas y archivos más pesados", "drive-harddisk-symbolic", "storage disk usage size"),
    ToolEntry("dups", "Almacenamiento", "Buscador de Duplicados", "Detección exacta por tamaño + SHA-256 y borrado seguro", "edit-copy-symbolic", "duplicate sha256"),
    ToolEntry("cleaner", "Almacenamiento", "Limpiador de Basura USB", "Elimina .DS_Store, ._, Thumbs.db, desktop.ini, $RECYCLE.BIN", "user-trash-symbolic", "clean junk ds_store"),
    ToolEntry("renamer", "Almacenamiento", "Renombrado por Lotes", "Prefijos, sufijos, buscar/reemplazar, mayúsculas y numeración", "document-edit-symbolic", "batch rename"),
    # Seguridad y Red
    ToolEntry("vault", "Seguridad y Red", "AndroVault AES-256", "Caja fuerte cifrada AES-256-GCM (.avlt) para archivos y carpetas", "changes-prevent-symbolic", "aes vault encrypt decrypt"),
    ToolEntry("vaccine", "Seguridad y Red", "Vacuna Autorun & Malware", "Inmunizador autorun.inf, escáner heurístico y cuarentena", "security-high-symbolic", "malware vaccine autorun quarantine"),
    ToolEntry("badusb", "Seguridad y Red", "BadUSB Guard (HID)", "Inspección de teclados HID USB y alerta en vivo udev", "input-keyboard-symbolic", "badusb hid keyboard"),
    ToolEntry("wifi", "Seguridad y Red", "Servidor Wi-Fi USB (HTTP)", "Comparte tu USB o carpeta en red local con PIN opcional", "network-wireless-symbolic", "wifi http server share"),
    # Hardware, Kernel y NFC
    ToolEntry("hardware", "Hardware y Kernel", "Consola UART, ADB & APK", "Terminal serial USB, ADB/Fastboot y extractor de APKs", "utilities-terminal-symbolic", "uart serial adb fastboot apk"),
    ToolEntry("kernel", "Hardware y Kernel", "Inspector USB & Kernel Monitor", "Descriptores sysfs/VID:PID, historial USB y monitor udev/dmesg", "preferences-system-symbolic", "usb descriptors dmesg udev"),
    ToolEntry("triage", "Hardware y Kernel", "Energía, Térmica & Auto-Triage", "Sensores térmicos, bMaxPower y autodiagnóstico de dependencias", "dialog-information-symbolic", "thermal power self-test triage"),
    ToolEntry("scripts", "Hardware y Kernel", "Script Runner", "Ejecutor de scripts Bash de mantenimiento y presets", "text-x-script-symbolic", "script bash runner"),
    ToolEntry("nfc", "Hardware y Kernel", "Suite NFC Linux (PC/SC & NDEF)", "Lectores USB ACR122U/libnfc + codificador/decodificador NDEF", "nfc-symbolic", "nfc ndef acr122u"),
)


class HomeDashboardView(Gtk.ScrolledWindow):
    """Live hardware summary + categorized tool launcher cards."""

    def __init__(self, on_navigate: Callable[[str], None]) -> None:
        super().__init__(vexpand=True, hexpand=True)
        self._on_navigate = on_navigate

        clamp = Adw.Clamp(maximum_size=900, margin_top=18, margin_bottom=24, margin_start=16, margin_end=16)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        clamp.set_child(root)
        self.set_child(clamp)

        # Hero status card
        hero = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        hero.add_css_class("androfus-card")
        title = Gtk.Label(label=f"Androfus Suite para Linux  •  v{__version__}", xalign=0.0)
        title.add_css_class("androfus-welcome-title")
        sub = Gtk.Label(
            label="23 herramientas nativas GTK4 / Libadwaita para USB booteables, MultiBoot, análisis forense, seguridad y hardware.",
            xalign=0.0,
            wrap=True,
        )
        sub.add_css_class("androfus-welcome-subtitle")

        stats_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.usb_badge = Gtk.Label(label="USBs: …")
        self.usb_badge.add_css_class("androfus-badge")
        self.desc_badge = Gtk.Label(label="Bus USB: …")
        self.desc_badge.add_css_class("androfus-badge")
        self.serial_badge = Gtk.Label(label="UART: …")
        self.serial_badge.add_css_class("androfus-badge")
        refresh_btn = Gtk.Button.new_from_icon_name("view-refresh-symbolic")
        refresh_btn.add_css_class("flat")
        refresh_btn.set_tooltip_text("Actualizar estado de hardware")
        refresh_btn.connect("clicked", lambda *_: self.refresh_stats())
        stats_row.append(self.usb_badge)
        stats_row.append(self.desc_badge)
        stats_row.append(self.serial_badge)
        stats_row.append(refresh_btn)

        hero.append(title)
        hero.append(sub)
        hero.append(stats_row)
        root.append(hero)

        # Categorized launch groups
        by_cat: dict[str, list[ToolEntry]] = {}
        for entry in TOOL_REGISTRY:
            if entry.page_id == "home":
                continue
            by_cat.setdefault(entry.category, []).append(entry)

        for category, items in by_cat.items():
            grp = Adw.PreferencesGroup(title=category)
            for item in items:
                row = Adw.ActionRow(title=item.title, subtitle=item.subtitle, activatable=True)
                row.add_prefix(Gtk.Image.new_from_icon_name(item.icon_name))
                row.add_suffix(Gtk.Image.new_from_icon_name("go-next-symbolic"))
                row.connect("activated", lambda _r, pid=item.page_id: self._on_navigate(pid))
                grp.add(row)
            root.append(grp)

        self.refresh_stats()

    def refresh_stats(self) -> None:
        try:
            usbs = len(list_usb_disks())
        except Exception:  # noqa: BLE001
            usbs = 0
        try:
            descs = len(list_usb_descriptors())
        except Exception:  # noqa: BLE001
            descs = 0
        try:
            uarts = len(list_serial_ports())
        except Exception:  # noqa: BLE001
            uarts = 0
        self.usb_badge.set_label(f"USBs extraíbles: {usbs}")
        self.desc_badge.set_label(f"Dispositivos USB: {descs}")
        self.serial_badge.set_label(f"Puertos UART: {uarts}")
