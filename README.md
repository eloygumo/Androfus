<div align="center">

<img src="assets/androfus-logo.png" alt="Androfus Logo" width="240" />

<br />

**15-Module Open-Source USB Engineering Suite for Linux**  
*Bootable USB Creator · MultiBoot Studio · GParted-Style Partitioner · SMART & Benchmarks · AndroVault Ultra*

<br />

[![CI & Debian Package Build](https://github.com/eloygumo/Androfus/actions/workflows/ci.yml/badge.svg)](https://github.com/eloygumo/Androfus/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/eloygumo/Androfus?color=16a34a&label=Release)](https://github.com/eloygumo/Androfus/releases/latest)
[![License: GPL-3.0](https://img.shields.io/badge/License-GPL--3.0-16a34a.svg)](LICENSE)
[![Platform](https://img.shields.io/badge/Linux-Debian%20%7C%20Ubuntu%20%7C%20Mint-2c2c2e.svg)](#installation)
[![Google Play](https://img.shields.io/badge/Android-Google%20Play-16181a.svg?logo=googleplay&logoColor=34A853)](https://play.google.com/store/apps/details?id=com.eloygm.androfus)

<p>
  <a href="https://androfus.com"><strong>Website</strong></a> &nbsp;·&nbsp;
  <a href="https://play.google.com/store/apps/details?id=com.eloygm.androfus"><strong>Google Play App</strong></a> &nbsp;·&nbsp;
  <a href="#installation"><strong>Install on Debian</strong></a> &nbsp;·&nbsp;
  <a href="#15-usb-engineering-modules"><strong>15 Modules</strong></a> &nbsp;·&nbsp;
  <a href="#cli--full-screen-tui"><strong>CLI &amp; TUI</strong></a> &nbsp;·&nbsp;
  <a href="https://eloygumo.github.io/Androfus/"><strong>APT Repo</strong></a>
</p>

</div>

---

## Why Androfus?

Built with **Python 3 + GTK4 + Libadwaita** in a clean, distraction-free workstation design (*Graphite & Emerald*), Androfus replaces half a dozen separate USB tools with one cohesive suite — available as a **native desktop app**, a **full-screen `cfdisk`-style terminal UI** (`androfus --menu`), and a **scriptable CLI**.

| | Highlight | Details |
| :--- | :--- | :--- |
| **🛡️** | **Polkit System-Disk Guard** | The GUI never runs as `root`. Privileged writes run inside `/usr/libexec/androfus-helper` via `pkexec` and strictly block `/`, `/boot`, `/home`, and internal SATA/NVMe disks. |
| **⚡** | **Desktop GUI + Terminal TUI** | Launch `androfus` on GNOME/KDE/XFCE or run `androfus --menu` over SSH or headless Linux. |
| **🔐** | **AndroVault Ultra & LUKS2** | Proprietary `.avlt v2` cascade encryption (**ChaCha20-Poly1305 + AES-256-GCM + Scrypt + PBKDF2-SHA512**) unreadable outside Androfus, plus native LUKS2 support. |
| **🌍** | **Automatic Localization** | **English (`en`)** by default across GUI, TUI, and CLI, with automatic **Spanish (`es`)** detection from Linux system locale or manual override via `--lang`. |

> [!TIP]
> **Looking for the Android USB-OTG app?** Download **Androfus on Google Play** → [**play.google.com/store/apps/details?id=com.eloygm.androfus**](https://play.google.com/store/apps/details?id=com.eloygm.androfus) or visit [**androfus.com**](https://androfus.com).

---

## Installation

### Debian / Ubuntu / Linux Mint / Pop!_OS (Official Signed APT Repo — Recommended)

```bash
curl -fsSL https://eloygumo.github.io/Androfus/pubkey.gpg | sudo gpg --dearmor -o /usr/share/keyrings/androfus.gpg
echo "deb [signed-by=/usr/share/keyrings/androfus.gpg] https://eloygumo.github.io/Androfus stable main" | sudo tee /etc/apt/sources.list.d/androfus.list
sudo apt update
sudo apt install androfus
```

Future releases update automatically whenever you run `sudo apt update && sudo apt upgrade`.

### Direct `.deb` Package (Offline / Manual)

```bash
curl -fLO https://github.com/eloygumo/Androfus/releases/download/v1.0.0/androfus_1.0.0_all.deb
sudo apt install ./androfus_1.0.0_all.deb
```

### Run from Source (Any Linux)

```bash
git clone https://github.com/eloygumo/Androfus.git
cd Androfus
PYTHONPATH=src python3 -m androfus
```

<details>
<summary><strong>Optional power packages &amp; clean uninstall</strong></summary>

Install optional system tools for SMART telemetry, LUKS2, incremental `rsync`, GPT repair, and Btrfs:

```bash
sudo apt install smartmontools cryptsetup rsync gdisk btrfs-progs
```

To uninstall Androfus and remove the APT repository cleanly:

```bash
sudo apt remove androfus
sudo rm -f /etc/apt/sources.list.d/androfus.list /usr/share/keyrings/androfus.gpg
sudo apt update
```

</details>

---

## 15 USB Engineering Modules

100% focused on physical USB storage, diagnostics, security, and serial hardware — zero VM/QEMU or NFC clutter.

### 1. Flashing, MultiBoot, Partitions & Formatting

| # | Module | Capabilities |
| :-: | :--- | :--- |
| **01** | **USB Flasher & OS Downloader** | ISO, IMG, RAW & on-the-fly `.gz`/`.xz`/`.zst`/`.zip` decompression; simultaneous **Multi-USB flashing**; Windows 10/11 (`install.wim` >4 GiB Split + TPM/RAM/SecureBoot bypass); UEFI/BIOS/Secure Boot detection; Linux Live persistence (`casper-rw`); SHA-256 verification, ETA & official Linux ISO downloader. |
| **02** | **MultiBoot Studio** | Dual UEFI + Legacy BIOS **GRUB2** and **Ventoy** integration; categorized ISO folders (`Linux`, `Windows`, `Rescue`, `Tools`); customizable boot menu; bootloader updates keeping ISOs; independent `.dat` persistence per distro & ISO compatibility check. |
| **03** | **Partition Manager** | Integrated **GParted-style** Cairo visual partition map: create, delete, resize, move/copy partitions, edit labels & UUIDs, create/convert GPT ↔ MBR tables, manage flags, align/inspect unallocated space & mount/unmount. |
| **04** | **Advanced Formatter (12 FS)** | `FAT16`, `FAT32`, `exFAT`, `NTFS`, `EXT2`, `EXT3`, `EXT4`, `Btrfs`, `XFS`, `F2FS`, `UDF`, and `Linux Swap`; quick or full overwrite; configurable cluster size & secure erase (`Zero`, `CSPRNG`, `DoD-3`, `TRIM`). |

### 2. Diagnostics, Benchmarks, Cloning & Recovery

| # | Module | Capabilities |
| :-: | :--- | :--- |
| **05** | **Storage Diagnostics** | Non-destructive bad-block scan, counterfeit **fake-capacity USB detector**, filesystem integrity checks, SMART telemetry & drive temperature, kernel I/O errors, stability/jitter analysis & auto-diagnosis. |
| **06** | **Benchmarks (KDiskMark Style)** | Sequential & random 4K read/write speeds, IOPS, average/P95 latency, live sustained throughput chart, persistent benchmark history & side-by-side device comparison. |
| **07** | **Cloning & Backups** | Direct USB-to-USB cloning, partition cloning, full 1:1 & compressed images, incremental `rsync` backups, resumable error-tolerant `.map` rescue cloning, verification & `sfdisk` partition table backup/restore. |
| **08** | **Recovery & Repair** | Signature file carving (`PNG`, `JPG`, `PDF`, `ZIP`, `ELF`, `SQLite`) with preview, lost partition scanning, filesystem/GPT/MBR & boot-sector repair, disk-image recovery & recovery reports. |

### 3. USB Inspector, Monitor, Security & Advanced Storage

| # | Module | Capabilities |
| :-: | :--- | :--- |
| **09** | **USB Inspector** | Vendor ID (`VID`), Product ID (`PID`), manufacturer, serial number, USB version, negotiated speed, declared `bMaxPower`, descriptors, interfaces, endpoints, kernel driver & full USB hub tree. |
| **10** | **Live USB Monitor** | Real-time connect/disconnect logging, kernel events (`dmesg`), live block read/write throughput, error alerts, connected device history & log export. |
| **11** | **USB Security & AndroVault Ultra** | Exclusive **AndroVault Ultra (`.avlt v2`)** cascade encryption, **LUKS2** volumes (`cryptsetup`), unknown-device detection, VID:PID whitelist/blacklist, **USBGuard**, forensic Read-Only mount, **ClamAV** & heuristic scanner, **GPG** verification, `autorun.inf` vaccine, **BadUSB HID** guard & PIN-protected Wi-Fi USB LAN server. |
| **12** | **Advanced Storage & Cleanup** | Disk Hex & LBA sector/metadata viewer, byte-by-byte binary comparator, `MD5 / SHA-256 / SHA-512` hash generator, image trimmer/compressor, storage space analyzer, SHA-256 duplicate finder, USB junk cleaner & collision-safe batch renamer. |

### 4. Serial UART, Developer Tools & Management

| # | Module | Capabilities |
| :-: | :--- | :--- |
| **13** | **USB Serial UART** | Auto-detect `CH340`, `CP210x`, `FTDI` & `PL2303` adapters; configurable baud rate, data bits, parity & stop bits; interactive terminal & session log export. |
| **14** | **Developer Tools** | Authorized Android **ADB** & **Fastboot** manager, APK extractor, **MTP** file transfer (`gio`), **HID** device inspector & `udev` permissions/rule generator. |
| **15** | **Management & Reports** | One-click complete reports (**PDF, JSON, CSV, TXT**), concurrent background task queue, safe Bash script presets, USB Self-Test, persistent app renaming & automatic EN/ES localization. |

---

## CLI & Full-Screen TUI

```bash
androfus                               # Launch GTK4 / Libadwaita GUI (auto-TUI if headless)
androfus --menu                        # Full-screen cfdisk-style terminal UI
androfus --plain-menu                  # Line-based interactive terminal menu
androfus help                          # Complete help guide (commands & 15 modules)
androfus welcome                       # Green USB logo welcome banner
androfus --lang auto                   # Auto system locale (English default, auto ES)
androfus --lang en                     # Force English across GUI / TUI / CLI
androfus --lang es                     # Force Spanish across GUI / TUI / CLI
androfus --list-usb                    # List safe removable USB drives
androfus --inspect /path/to/debian.iso # Detect OS, UEFI/BIOS, Secure Boot & WIM
androfus --hash /path/to/image.iso     # Print MD5 / SHA-256 / SHA-512 checksums
androfus --compare a.img b.img         # Byte-by-byte binary image comparator
androfus --report report.pdf           # Export 1-click PDF / JSON / CSV / TXT report
androfus --self-test                   # Audit USB, FS, SMART & encryption dependencies
androfus --set-name "My USB Lab"       # Customize suite display name
```

Temporarily override language for a single invocation:

```bash
ANDROFUS_LANG=es androfus help
ANDROFUS_LANG=en androfus --menu
```

---

## Security Architecture

> [!IMPORTANT]
> **System-disk safety first:** `/usr/libexec/androfus-helper` validates every target device **before** opening any block device or checking formatting binaries. Any disk hosting `/`, `/boot`, `/home`, read-only media, or internal SATA/NVMe storage is rejected immediately with `UnsafeDeviceError` (exit code `2`).

---

## Development & Testing

```bash
# Run all 51 unit tests
PYTHONPATH=src python3 -m unittest discover -s tests -v

# Build a Debian .deb package locally
./scripts/build_deb.sh
```

---

<div align="center">

Licensed under [**GNU General Public License v3.0 (GPL-3.0-or-later)**](LICENSE)  
Made by [**eloygumo**](https://github.com/eloygumo) · [**androfus.com**](https://androfus.com) · [**Google Play**](https://play.google.com/store/apps/details?id=com.eloygm.androfus)

</div>
