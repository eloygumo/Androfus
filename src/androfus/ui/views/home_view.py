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
from androfus.core.i18n import tr as _  # noqa: E402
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
    ToolEntry("home", "Overview", "Dashboard", "System summary, task queue, and quick module launcher", "view-grid-symbolic", "dashboard inicio home"),
    # 1. Flashing & 2. MultiBoot & Downloads
    ToolEntry("iso", "1. Flashing & Boot", "USB Image Flasher", "ISO, IMG, RAW, auto-decompression, Multi-USB, Win11, UEFI/BIOS, Secure Boot & persistence", "media-optical-symbolic", "rufus windows linux iso img raw dd multi usb persistence"),
    ToolEntry("multiboot", "1. Flashing & Boot", "MultiBoot (GRUB2 & Ventoy)", "Categories, bootloader update, custom boot menu, per-distro persistence & ISO validation", "drive-multidisk-symbolic", "ventoy grub multiboot boot"),
    ToolEntry("os_dl", "1. Flashing & Boot", "Linux Distro Downloader", "Direct download for Debian, Ubuntu, Mint, Fedora, Arch, Kali, Tails, Clonezilla & Rescue", "folder-download-symbolic", "download iso linux distro"),
    # 3. Partitions & 4. Formatting
    ToolEntry("partitions", "2. Partitions & Formatting", "Partition Manager", "GParted-style visual map, create, resize, copy, labels, UUID, GPT/MBR, flags & mount", "view-list-symbolic", "gparted partition gpt mbr uuid label flag mount"),
    ToolEntry("format", "2. Partitions & Formatting", "Advanced Formatter (12 FS)", "FAT16, FAT32, exFAT, NTFS, EXT2/3/4, Btrfs, XFS, F2FS, UDF, Swap, cluster & secure erase", "drive-harddisk-usb-symbolic", "format fat16 fat32 exfat ntfs ext4 btrfs xfs f2fs udf swap cluster wipe"),
    # 5. Diagnostics & 6. Benchmarks
    ToolEntry("diagnostics", "3. Diagnostics & Benchmarks", "Storage Diagnostics", "SMART, temperature, bad blocks, fake capacity test, I/O errors, stability & auto-diagnosis", "dialog-information-symbolic", "smart temp badblocks fake usb io stability"),
    ToolEntry("benchmark", "3. Diagnostics & Benchmarks", "Benchmarks (KDiskMark Style)", "Sequential, Random 4K, IOPS, latency, live sustained chart, history & device compare", "speedometer-symbolic", "benchmark crystaldiskmark kdiskmark iops latency graph"),
    # 7. Cloning & 8. Recovery
    ToolEntry("backup", "4. Cloning & Recovery", "Cloning & Backups", "USB-to-USB, partitions, full/compressed images, incremental rsync, resumable rescue & partition tables", "document-save-symbolic", "clone backup img rsync ddrescue sfdisk"),
    ToolEntry("recovery", "4. Cloning & Recovery", "Recovery & Repair", "Signature file carving, preview, lost partitions, FS/GPT/MBR repair & recovery reports", "edit-undo-symbolic", "recover testdisk photorec carve gpt mbr fsck"),
    # 9. Inspector & 10. Monitor & 11. Security & 12. Advanced Storage
    ToolEntry("usb_inspector", "5. Inspector, Monitor & Security", "USB Inspector & Monitor", "VID/PID, manufacturer, USB protocol, endpoints, driver, hub tree, live R/W traffic & logs", "preferences-system-symbolic", "vid pid endpoints driver tree monitor traffic dmesg"),
    ToolEntry("security", "5. Inspector, Monitor & Security", "USB Security, Vault Ultra & LUKS2", "Exclusive AndroVault Ultra, LUKS2, Whitelist/Blacklist, USBGuard, BadUSB, ClamAV, GPG & Wi-Fi RO", "security-high-symbolic", "vault luks usbguard clamav badusb whitelist gpg"),
    ToolEntry("advanced_storage", "5. Inspector, Monitor & Security", "Advanced Storage & Cleanup", "Hex LBA sector viewer, binary comparator, MD5/SHA-256/512, analyzer, duplicates, junk & rename", "accessories-text-editor-symbolic", "hex lba compare binary hash md5 sha256 sha512 duplicates"),
    # 13. Serial & 14. DevTools & 15. Management / Reports
    ToolEntry("serial_dev", "6. Serial, DevTools & Management", "USB Serial UART & DevTools", "UART (CH340/CP210x/FTDI/PL2303, framing & log), ADB, Fastboot, MTP, HID & udev rules", "utilities-terminal-symbolic", "uart serial ch340 ftdi cp210x adb fastboot mtp hid udev"),
    ToolEntry("management", "6. Serial, DevTools & Management", "Reports, Queue & Settings", "1-click reports (PDF/JSON/CSV/TXT), task queue, Self-Test, language & app branding", "preferences-desktop-symbolic", "report json csv txt pdf queue settings rename language"),
)


class HomeDashboardView(Gtk.ScrolledWindow):
    """Workstation Dashboard showing custom brand name, live hardware counters, and 15-module launcher."""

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
        self.title_lbl = Gtk.Label(
            label=_("{name} — USB Engineering Suite v{ver}", name=get_app_name(), ver=__version__),
            xalign=0.0,
        )
        self.title_lbl.add_css_class("androfus-welcome-title")
        sub = Gtk.Label(
            label=_(
                "Professional Linux suite for Multi-USB flashing, MultiBoot, GParted-style partitioning, SMART diagnostics, benchmarks, cloning, recovery, exclusive encryption & USB analysis."
            ),
            xalign=0.0,
            wrap=True,
        )
        sub.add_css_class("androfus-welcome-subtitle")

        stats_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.usb_badge = Gtk.Label(label=_("USBs: …"))
        self.usb_badge.add_css_class("androfus-badge")
        self.desc_badge = Gtk.Label(label=_("USB Bus: …"))
        self.desc_badge.add_css_class("androfus-badge")
        self.serial_badge = Gtk.Label(label=_("UART: …"))
        self.serial_badge.add_css_class("androfus-badge")
        self.queue_badge = Gtk.Label(label=_("Tasks: 0"))
        self.queue_badge.add_css_class("androfus-badge")
        refresh_btn = Gtk.Button.new_from_icon_name("view-refresh-symbolic")
        refresh_btn.add_css_class("flat")
        refresh_btn.set_tooltip_text(_("Refresh status"))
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
            grp = Adw.PreferencesGroup(title=_(category))
            for item in items:
                row = Adw.ActionRow(title=_(item.title), subtitle=_(item.subtitle), activatable=True)
                row.add_prefix(Gtk.Image.new_from_icon_name(item.icon_name))
                row.add_suffix(Gtk.Image.new_from_icon_name("go-next-symbolic"))
                row.connect("activated", lambda _r, pid=item.page_id: self._on_navigate(pid))
                grp.add(row)
            root.append(grp)

        self.refresh_stats()

    def update_brand_title(self, app_name: str) -> None:
        self.title_lbl.set_label(_("{name} — USB Engineering Suite v{ver}", name=app_name, ver=__version__))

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
        self.usb_badge.set_label(_("Removable USBs: {count}", count=usbs))
        self.desc_badge.set_label(_("USB Devices: {count}", count=descs))
        self.serial_badge.set_label(_("UART Ports: {count}", count=uarts))
        self.queue_badge.set_label(_("Active Tasks: {count}", count=active_tasks))
