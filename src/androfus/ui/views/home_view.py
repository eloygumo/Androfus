"""Central 15-module USB Suite Registry + Workstation Home Dashboard."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402

from androfus import __version__  # noqa: E402
from androfus.core.config import get_app_name  # noqa: E402
from androfus.core.disks import list_usb_disks  # noqa: E402
from androfus.core.kernel_lab import list_usb_descriptors  # noqa: E402
from androfus.core.serial_lab import list_serial_ports  # noqa: E402
from androfus.core.task_queue import TaskQueueManager  # noqa: E402


@dataclass(frozen=True)
class ToolEntry:
    page_id: str
    category: str
    title: str
    subtitle: str
    icon_name: str
    keywords: str = ""


TOOL_REGISTRY: tuple[ToolEntry, ...] = (
    ToolEntry("home", "General", "Panel General", "Resumen del sistema, cola de tareas y acceso rápido", "view-grid-symbolic", "dashboard inicio home"),
    # 1. Grabación & 2. Multiboot & Descargas
    ToolEntry("iso", "1. Grabación y Arranque", "Grabador de Imágenes USB", "ISO, IMG, RAW, compresión automática, Multi-USB, Win11, UEFI/BIOS, Secure Boot y persistencia", "media-optical-symbolic", "rufus windows linux iso img raw dd multi usb persistence"),
    ToolEntry("multiboot", "1. Grabación y Arranque", "MultiBoot (GRUB2 y Ventoy)", "Categorías, gestor de arranque, menú personalizado, persistencia por distro y validación", "drive-multidisk-symbolic", "ventoy grub multiboot boot"),
    ToolEntry("os_dl", "1. Grabación y Arranque", "Descargador de Distros Linux", "Descarga directa de ISOs oficiales Debian, Ubuntu, Mint, Fedora, Arch, Kali, Tails, Clonezilla", "folder-download-symbolic", "download iso linux distro"),
    # 3. Particiones & 4. Formateo
    ToolEntry("partitions", "2. Particiones y Formateo", "Gestor de Particiones", "Mapa visual estilo GParted, crear, redimensionar, copiar, etiquetas, UUID, GPT/MBR, flags y montaje", "view-list-symbolic", "gparted partition gpt mbr uuid label flag mount"),
    ToolEntry("format", "2. Particiones y Formateo", "Formateador Avanzado (12 FS)", "FAT16, FAT32, exFAT, NTFS, EXT2/3/4, Btrfs, XFS, F2FS, UDF, Swap, clúster y borrado seguro", "drive-harddisk-usb-symbolic", "format fat16 fat32 exfat ntfs ext4 btrfs xfs f2fs udf swap cluster wipe"),
    # 5. Diagnóstico & 6. Benchmarks
    ToolEntry("diagnostics", "3. Diagnóstico y Benchmarks", "Diagnóstico de Almacenamiento", "SMART, temperatura, bloques defectuosos, USB falso, errores E/S, estabilidad y autodiagnóstico", "dialog-information-symbolic", "smart temp badblocks fake usb io stability"),
    ToolEntry("benchmark", "3. Diagnóstico y Benchmarks", "Benchmarks (Estilo KDiskMark)", "Secuencial, 4K aleatorio, IOPS, latencia, curva sostenida en gráfico, historial y comparación", "speedometer-symbolic", "benchmark crystaldiskmark kdiskmark iops latency graph"),
    # 7. Clonado & 8. Recuperación
    ToolEntry("backup", "4. Clonado y Recuperación", "Clonado y Copias de Seguridad", "USB a USB, particiones, imágenes completas/comprimidas, rsync incremental, rescate reanudable y tablas", "document-save-symbolic", "clone backup img rsync ddrescue sfdisk"),
    ToolEntry("recovery", "4. Clonado y Recuperación", "Recuperación y Reparación", "Carving por firmas, previsualización, particiones perdidas, reparar FS/GPT/MBR e informes", "edit-undo-symbolic", "recover testdisk photorec carve gpt mbr fsck"),
    # 9. Inspector & 10. Monitorización & 11. Seguridad & 12. Avanzadas
    ToolEntry("usb_inspector", "5. Inspector, Monitor y Seguridad", "Inspector y Monitor USB", "VID/PID, fabricante, protocolo, endpoints, driver, árbol USB, tráfico R/W en vivo y logs", "preferences-system-symbolic", "vid pid endpoints driver tree monitor traffic dmesg"),
    ToolEntry("security", "5. Inspector, Monitor y Seguridad", "Seguridad USB, Vault Ultra y LUKS2", "AndroVault Ultra exclusivo, LUKS2, Whitelist/Blacklist, USBGuard, BadUSB, ClamAV, GPG y Wi-Fi RO", "security-high-symbolic", "vault luks usbguard clamav badusb whitelist gpg"),
    ToolEntry("advanced_storage", "5. Inspector, Monitor y Seguridad", "Herramientas Avanzadas y Limpieza", "Visor Hex LBA, comparador binario, MD5/SHA-256/512, analizador, duplicados, basura y lotes", "accessories-text-editor-symbolic", "hex lba compare binary hash md5 sha256 sha512 duplicates"),
    # 13. Serie & 14. DevTools & 15. Informes / Ajustes
    ToolEntry("serial_dev", "6. Serie, DevTools y Gestión", "Serie UART y DevTools", "UART (CH340/CP210x/FTDI/PL2303, bits/paridad), ADB, Fastboot, MTP, HID y reglas udev", "utilities-terminal-symbolic", "uart serial ch340 ftdi cp210x adb fastboot mtp hid udev"),
    ToolEntry("management", "6. Serie, DevTools y Gestión", "Informes, Cola y Ajustes", "Informes en 1 clic (JSON/CSV/TXT/PDF), cola de tareas, Self-Test y cambiar nombre de la app", "preferences-desktop-symbolic", "report json csv txt pdf queue settings rename"),
)


class HomeDashboardView(Gtk.ScrolledWindow):
    """Serious Workstation Dashboard showing custom brand name, hardware state, and 15-module launcher."""

    def __init__(self, on_navigate: Callable[[str], None], task_queue: TaskQueueManager) -> None:
        super().__init__(vexpand=True, hexpand=True)
        self._on_navigate = on_navigate
        self._task_queue = task_queue

        clamp = Adw.Clamp(maximum_size=920, margin_top=18, margin_bottom=24, margin_start=16, margin_end=16)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        clamp.set_child(root)
        self.set_child(clamp)

        hero = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        hero.add_css_class("androfus-card")
        self.title_lbl = Gtk.Label(label=f"{get_app_name()} — USB Engineering Suite v{__version__}", xalign=0.0)
        self.title_lbl.add_css_class("androfus-welcome-title")
        sub = Gtk.Label(
            label="Plataforma profesional Linux para grabación multi-USB, MultiBoot, particionado, diagnóstico SMART, benchmarks, clonación, recuperación, cifrado exclusivo y análisis USB.",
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
        self.queue_badge = Gtk.Label(label="Tareas: 0")
        self.queue_badge.add_css_class("androfus-badge")
        refresh_btn = Gtk.Button.new_from_icon_name("view-refresh-symbolic")
        refresh_btn.add_css_class("flat")
        refresh_btn.set_tooltip_text("Actualizar estado")
        refresh_btn.connect("clicked", lambda *_: self.refresh_stats())
        for w in (self.usb_badge, self.desc_badge, self.serial_badge, self.queue_badge, refresh_btn):
            stats_row.append(w)

        hero.append(self.title_lbl)
        hero.append(sub)
        hero.append(stats_row)
        root.append(hero)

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

    def update_brand_title(self, app_name: str) -> None:
        self.title_lbl.set_label(f"{app_name} — USB Engineering Suite v{__version__}")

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
        active_tasks = sum(1 for t in self._task_queue.list_tasks() if t.status in {"QUEUED", "RUNNING"})
        self.usb_badge.set_label(f"USBs extraíbles: {usbs}")
        self.desc_badge.set_label(f"Dispositivos USB: {descs}")
        self.serial_badge.set_label(f"Puertos UART: {uarts}")
        self.queue_badge.set_label(f"Tareas activas: {active_tasks}")
