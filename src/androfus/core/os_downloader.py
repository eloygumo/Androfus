"""Official Linux & Rescue ISO catalog and streaming HTTPS downloader."""

from __future__ import annotations

import os
import threading
import time
import urllib.request
from dataclasses import dataclass
from typing import Callable

from androfus import __version__

ProgressCallback = Callable[[float, str, float], None]


@dataclass(frozen=True)
class OsCatalogEntry:
    id: str
    name: str
    category: str
    arch: str
    approx_size: str
    url: str
    homepage: str
    notes: str


OS_CATALOG: tuple[OsCatalogEntry, ...] = (
    OsCatalogEntry(
        id="debian-live",
        name="Debian 12/13 Live (GNOME amd64)",
        category="Linux Desktop",
        arch="x86_64",
        approx_size="~3.2 GiB",
        url="https://cdimage.debian.org/debian-cd/current-live/amd64/iso-hybrid/debian-live-12.9.0-amd64-gnome.iso",
        homepage="https://www.debian.org/CD/live/",
        notes="Official Debian Live hybrid ISO (check Debian mirror for newest point release).",
    ),
    OsCatalogEntry(
        id="ubuntu-lts",
        name="Ubuntu 24.04.2 LTS Desktop",
        category="Linux Desktop",
        arch="x86_64",
        approx_size="~5.9 GiB",
        url="https://releases.ubuntu.com/24.04/ubuntu-24.04.2-desktop-amd64.iso",
        homepage="https://ubuntu.com/download/desktop",
        notes="Official Ubuntu LTS desktop image.",
    ),
    OsCatalogEntry(
        id="linux-mint",
        name="Linux Mint 22.1 Cinnamon",
        category="Linux Desktop",
        arch="x86_64",
        approx_size="~2.9 GiB",
        url="https://mirrors.edge.kernel.org/linuxmint/stable/22.1/linuxmint-22.1-cinnamon-64bit.iso",
        homepage="https://linuxmint.com/download.php",
        notes="Beginner-friendly Ubuntu-based desktop distribution.",
    ),
    OsCatalogEntry(
        id="fedora-ws",
        name="Fedora Workstation 41 Live",
        category="Linux Desktop",
        arch="x86_64",
        approx_size="~2.3 GiB",
        url="https://download.fedoraproject.org/pub/fedora/linux/releases/41/Workstation/x86_64/iso/Fedora-Workstation-Live-x86_64-41-1.4.iso",
        homepage="https://fedoraproject.org/workstation/download",
        notes="Upstream GNOME workstation release.",
    ),
    OsCatalogEntry(
        id="arch-linux",
        name="Arch Linux (Monthly ISO)",
        category="Linux Minimal",
        arch="x86_64",
        approx_size="~1.1 GiB",
        url="https://geo.mirror.pkgbuild.com/iso/latest/archlinux-x86_64.iso",
        homepage="https://archlinux.org/download/",
        notes="Always resolves to the latest official Arch Linux ISO.",
    ),
    OsCatalogEntry(
        id="kali-live",
        name="Kali Linux Live (Security Audit)",
        category="Security & Pentest",
        arch="x86_64",
        approx_size="~4.3 GiB",
        url="https://cdimage.kali.org/current/kali-linux-live-amd64.iso",
        homepage="https://www.kali.org/get-kali/",
        notes="Official security auditing & forensic live system.",
    ),
    OsCatalogEntry(
        id="tails-os",
        name="Tails OS (Privacy & Tor Live)",
        category="Security & Privacy",
        arch="x86_64",
        approx_size="~1.5 GiB",
        url="https://download.tails.net/tails/stable/tails-amd64-6.12/tails-amd64-6.12.img",
        homepage="https://tails.net/install/",
        notes="Amnesic incognito live USB image (.img — flash in RAW DD mode).",
    ),
    OsCatalogEntry(
        id="clonezilla",
        name="Clonezilla Live (Disk Cloning)",
        category="Rescue & Backup",
        arch="x86_64",
        approx_size="~430 MiB",
        url="https://downloads.sourceforge.net/project/clonezilla/clonezilla_live_stable/3.2.0-5/clonezilla-live-3.2.0-5-amd64.iso",
        homepage="https://clonezilla.org/downloads.php",
        notes="Partition and full disk imaging/cloning rescue environment.",
    ),
    OsCatalogEntry(
        id="systemrescue",
        name="SystemRescue (Admin & Recovery)",
        category="Rescue & Backup",
        arch="x86_64",
        approx_size="~980 MiB",
        url="https://fastly-cdn.system-rescue.org/releases/11.03/systemrescue-11.03-amd64.iso",
        homepage="https://www.system-rescue.org/Download/",
        notes="Linux system repair, LVM/RAID/Btrfs/ZFS recovery toolkit.",
    ),
    OsCatalogEntry(
        id="gparted-live",
        name="GParted Live (Partitioning)",
        category="Rescue & Backup",
        arch="x86_64",
        approx_size="~560 MiB",
        url="https://downloads.sourceforge.net/project/gparted/gparted-live-stable/1.6.0-10/gparted-live-1.6.0-10-amd64.iso",
        homepage="https://gparted.org/download.php",
        notes="Dedicated live graphical disk partitioning environment.",
    ),
)


def list_os_catalog(category: str | None = None) -> list[OsCatalogEntry]:
    if not category or category.lower() == "all":
        return list(OS_CATALOG)
    cat_low = category.lower()
    return [entry for entry in OS_CATALOG if entry.category.lower() == cat_low]


def download_iso(
    url: str,
    dest_path: str,
    progress_cb: ProgressCallback | None = None,
    cancel_event: threading.Event | None = None,
    chunk_size: int = 1024 * 1024,
) -> dict[str, object]:
    """Stream-download an ISO/IMG file over HTTPS with progress & cancel support."""
    if not url.startswith(("https://", "http://")):
        raise ValueError(f"URL inválida: {url}")

    os.makedirs(os.path.dirname(os.path.abspath(dest_path)), exist_ok=True)
    part_path = f"{dest_path}.part"
    req = urllib.request.Request(
        url,
        headers={"User-Agent": f"Androfus-Linux/{__version__} (+https://github.com/eloygumo/Androfus)"},
    )

    downloaded = 0
    started = time.monotonic()
    last_emit = started

    try:
        with urllib.request.urlopen(req, timeout=30) as resp, open(part_path, "wb") as out:
            total_header = resp.headers.get("Content-Length")
            total = int(total_header) if total_header and total_header.isdigit() else 0

            while True:
                if cancel_event is not None and cancel_event.is_set():
                    raise InterruptedError("Descarga cancelada por el usuario.")
                chunk = resp.read(chunk_size)
                if not chunk:
                    break
                out.write(chunk)
                downloaded += len(chunk)
                now = time.monotonic()
                if progress_cb and (now - last_emit >= 0.25 or (total and downloaded >= total)):
                    elapsed = max(now - started, 0.001)
                    speed = (downloaded / (1024 * 1024)) / elapsed
                    pct = (downloaded / total * 100.0) if total > 0 else 0.0
                    mb_done = downloaded / (1024 * 1024)
                    mb_tot = total / (1024 * 1024) if total > 0 else 0.0
                    msg = (
                        f"Descargando {mb_done:.1f} / {mb_tot:.1f} MiB"
                        if total > 0
                        else f"Descargando {mb_done:.1f} MiB"
                    )
                    progress_cb(pct, msg, speed)
                    last_emit = now

        os.replace(part_path, dest_path)
    except Exception:
        if os.path.exists(part_path):
            try:
                os.remove(part_path)
            except OSError:
                pass
        raise

    if progress_cb:
        progress_cb(100.0, f"Descarga completada: {os.path.basename(dest_path)}", 0.0)
    return {"path": dest_path, "bytes": downloaded, "url": url}
