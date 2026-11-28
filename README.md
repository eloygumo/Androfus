# Androfus for Linux

**15-Module Open-Source Bootable USB Creator, Windows/Linux MultiBoot Studio, GParted-Style Partitioner, Storage Diagnostics & USB Hardware Engineering Suite for Linux.**

Built with **Python 3 + GTK4 + Libadwaita** in a clean workstation aesthetic (*Graphite & Emerald*), featuring **Polkit (`pkexec`)** privilege separation so the GUI never runs as `root`, automatic Linux system locale detection (**English `en` default**, automatic Spanish `es` when system locale is Spanish or via `--lang` / Settings), customizable application branding, and native **Debian / Ubuntu (`apt`)** and **Arch Linux (AUR)** packaging.

---

## Complete 15-Module USB Engineering Suite

100% accessible from the **GTK4/Libadwaita GUI**, the **full-screen `cfdisk`-style TUI** (`androfus --menu`), or **CLI automation**:

1. **USB Flasher & Official Distro Downloader:** ISO, IMG, RAW, and on-the-fly decompression (`.gz`, `.xz`, `.zst`, `.zip`); Windows 10/11 installers (`install.wim` Split + Win11 TPM/RAM/SecureBoot bypass) and Linux installers; automatic OS, UEFI, Legacy BIOS & Secure Boot detection; Linux Live persistence (`casper-rw`); post-write SHA-256 verification; simultaneous Multi-USB flashing and ETA estimation; official Linux/rescue ISO downloader.
2. **MultiBoot Studio (GRUB2 & Ventoy):** Initialize and update GRUB2 (`UEFI` + `Legacy BIOS`) or Ventoy integration; per-category ISO import/removal (`Linux`, `Windows`, `Rescue`, `Tools`); customizable boot menu; independent `.dat` persistence per distro; ISO compatibility validation.
3. **Integrated Partition Manager (GParted Style):** Interactive Cairo visual partition map; create, delete, resize, move/copy partitions; edit labels and UUIDs; create & safely convert GPT/MBR tables; manage partition flags, alignment, unallocated space, and mount/unmount.
4. **Advanced Formatter (12 Filesystems):** `FAT16`, `FAT32`, `exFAT`, `NTFS`, `EXT2`, `EXT3`, `EXT4`, `Btrfs`, `XFS`, `F2FS`, `UDF`, and `Linux Swap`; quick format or full overwrite; configurable cluster size and secure erase (`Zero`, `CSPRNG Random`, `DoD-3`, `TRIM`).
5. **Storage Diagnostics:** Bad-block scanning, counterfeit fake-capacity USB detector, filesystem integrity & checks, SMART telemetry and drive temperature, kernel I/O errors, stability/disconnect analysis, and automatic diagnosis.
6. **Benchmarks (CrystalDiskMark / KDiskMark Style):** Sequential and random 4K read/write speeds, IOPS, latency, live sustained throughput chart, persistent benchmark history, and side-by-side device comparison.
7. **Cloning & Backups:** Direct USB-to-USB cloning, partition cloning, full 1:1 and compressed images, incremental `rsync` file backups, resumable error-tolerant `.map` rescue cloning, copy verification, and `sfdisk` partition table backup/restore.
8. **Recovery & Repair:** Signature file carving (`PNG`, `JPG`, `PDF`, `ZIP`, `ELF`, `SQLite`) with recoverable file preview, lost partition scanning, filesystem, GPT, MBR & boot sector repair, disk-image recovery, and recovery reports.
9. **USB Inspector:** Vendor ID (VID), Product ID (PID), manufacturer, serial number, USB protocol version, negotiated speed, declared `bMaxPower`, descriptors, interfaces, endpoints, kernel driver identification, and USB hub tree.
10. **USB Monitor:** Live connect/disconnect logging, kernel events (`dmesg`), real-time block R/W traffic, error notifications, device history, and log export.
11. **USB Security & AndroVault Ultra:**
    - **AndroVault Ultra (`.avlt v2`):** Exclusive Androfus cascade encryption (**ChaCha20-Poly1305 + AES-256-GCM**) with dual KDF (**Scrypt + PBKDF2-HMAC-SHA512**); unreadable outside Androfus without the master passphrase (cannot be opened in Windows or Android).
    - **LUKS2 Volumes** (`cryptsetup`), unknown-device detection, Authorized/Blocked VID:PID lists, **USBGuard** integration, forensic Read-Only mount, **ClamAV** & heuristic malware scanning, **GPG** image signature verification, **`autorun.inf` Vaccine**, and real-time **BadUSB HID** guard.
    - **Wi-Fi USB LAN Server** with optional access PIN.
12. **Advanced Storage & Cleanup Tools:** Disk Hex & LBA sector/partition/metadata viewer, byte-by-byte binary comparator, `MD5 / SHA-256 / SHA-512` hash generator, image trimmer/compressor, storage space analyzer, SHA-256 duplicate finder, USB junk cleaner, and collision-safe batch renamer.
13. **USB Serial Communication (UART):** Auto-detection of `CH340`, `CP210x`, `FTDI`, and `PL2303` adapters, configurable baud rate, data bits, parity, and stop bits, interactive console, and session log export.
14. **Developer Tools:** Authorized Android ADB & Fastboot manager, APK extractor, MTP file transfer (`gio`), HID device inspector, and `udev` permissions & rule generator.
15. **Management, Reports & Localization:** One-click complete reports (**PDF, JSON, CSV, and TXT**), concurrent background task queue, safe Bash script runner, USB Self-Test, persistent application renaming, and automatic system localization (**English default**, auto **Spanish**, manual switch).

---

## Security & Polkit Protection
- `/usr/libexec/androfus-helper` (executed via `pkexec`) strictly blocks writes against any disk hosting `/`, `/boot`, `/home`, or internal SATA/NVMe drives.
- **Zero VM/QEMU or NFC clutter:** 100% focused on physical USB storage engineering, diagnostics, security, and hardware workflows.

---

## Installation on Debian / Ubuntu / Linux Mint / Pop!_OS (`apt`)

```bash
curl -fsSL https://eloygumo.github.io/Androfus/pubkey.gpg | sudo gpg --dearmor -o /usr/share/keyrings/androfus.gpg
echo "deb [signed-by=/usr/share/keyrings/androfus.gpg] https://eloygumo.github.io/Androfus stable main" | sudo tee /etc/apt/sources.list.d/androfus.list
sudo apt update
sudo apt install androfus
```

### Install from local `.deb`

```bash
sudo apt install ./androfus_1.0.0-1_all.deb
```

---

## Running from Source & CLI

```bash
git clone https://github.com/eloygumo/Androfus.git
cd Androfus
PYTHONPATH=src python3 -m androfus
```

```bash
androfus --menu                        # Full-screen cfdisk-style terminal UI
androfus --plain-menu                  # Line-based interactive terminal menu
androfus help                          # Complete help guide (commands & 15 modules)
androfus welcome                       # Green USB logo welcome banner
androfus --lang auto                   # Use system locale (English default, auto ES)
androfus --lang en                     # Force English across GUI / TUI / CLI
androfus --lang es                     # Force Spanish across GUI / TUI / CLI
androfus --list-usb                    # List detected safe removable USB drives
androfus --inspect /path/to/debian.iso # Detect OS, UEFI/BIOS, Secure Boot & WIM
androfus --hash /path/to/image.iso     # Print MD5 / SHA-256 / SHA-512 checksums
androfus --compare a.img b.img         # Byte-by-byte binary image comparison
androfus --report report.pdf           # Export 1-click PDF/JSON/CSV/TXT report
androfus --set-name "My USB Lab"       # Customize suite display name
```

Override language for a single invocation without changing saved preferences:

```bash
ANDROFUS_LANG=es androfus help
ANDROFUS_LANG=en androfus --menu
```

### Unit Tests & Debian `.deb` Build

```bash
ANDROFUS_LANG=en PYTHONPATH=src python3 -m unittest discover -s tests -v
./scripts/build_deb.sh
```

---

## License

[GNU General Public License v3.0 (GPL-3.0-or-later)](LICENSE) — Copyright © 2026 [eloygumo](https://github.com/eloygumo/Androfus).
