"""Androy MultiBoot USB Studio — GPT/MBR GRUB2 UEFI + BIOS multi-ISO builder."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import time
from typing import Callable

from androfus.core.disks import (
    format_bytes,
    partition_path,
    system_env,
    unmount_device_partitions,
    validate_target_device,
)

ProgressCallback = Callable[[float, str, float], None]


def generate_grub_cfg(data_label: str = "ANDROFUS_ISO") -> str:
    """Generate a dynamic GRUB2 config that auto-discovers ISOs inside /isos/."""
    return f"""# Androfus — Androy MultiBoot GRUB2 Configuration
insmod part_gpt
insmod part_msdos
insmod fat
insmod exfat
insmod ntfs
insmod ext2
insmod iso9660
insmod udf
insmod loopback
insmod regexp
insmod all_video

set timeout=15
set default=0
set menu_color_normal=white/black
set menu_color_highlight=black/green

search --no-floppy --set=isopart --label "{data_label}"

if [ -n "$isopart" ]; then
  for isofile in ($isopart)/isos/*.iso ($isopart)/isos/*.ISO; do
    if [ ! -e "$isofile" ]; then continue; fi
    regexp --set=isoname '^\\([^)]+\\)/isos/(.+)$' "$isofile"

    menuentry "ISO: $isoname" "$isofile" "$isoname" {{
      set iso="$2"
      set name="$3"
      set isopath="/isos/$name"
      loopback loop "$iso"

      # Ubuntu / Mint / Pop!_OS / Casper Live ISOs
      if [ -f (loop)/casper/vmlinuz ]; then
        linux (loop)/casper/vmlinuz boot=casper iso-scan/filename="$isopath" quiet splash ---
        if [ -f (loop)/casper/initrd ]; then
          initrd (loop)/casper/initrd
        elif [ -f (loop)/casper/initrd.lz ]; then
          initrd (loop)/casper/initrd.lz
        fi
      # Debian / Kali / Tails / Clonezilla Live ISOs
      elif [ -f (loop)/live/vmlinuz ]; then
        linux (loop)/live/vmlinuz boot=live findiso="$isopath" components quiet splash
        initrd (loop)/live/initrd.img
      # Arch / EndeavourOS / Manjaro
      elif [ -f (loop)/arch/boot/x86_64/vmlinuz-linux ]; then
        linux (loop)/arch/boot/x86_64/vmlinuz-linux img_dev="/dev/disk/by-label/{data_label}" img_loop="$isopath" earlymodules=loop
        initrd (loop)/arch/boot/x86_64/initramfs-linux.img
      # Fedora / RHEL / Rocky Workstation Live
      elif [ -f (loop)/images/pxeboot/vmlinuz ]; then
        linux (loop)/images/pxeboot/vmlinuz root=live:CDLABEL=Fedora iso-scan/filename="$isopath" rd.live.image quiet
        initrd (loop)/images/pxeboot/initrd.img
      # Fallback: load ISO internal grub.cfg if present
      elif [ -f (loop)/boot/grub/loopback.cfg ]; then
        set iso_path="$isopath"
        export iso_path
        configfile (loop)/boot/grub/loopback.cfg
      elif [ -f (loop)/boot/grub/grub.cfg ]; then
        set iso_path="$isopath"
        export iso_path
        configfile (loop)/boot/grub/grub.cfg
      else
        echo "No se encontró un perfil de arranque automático para $name."
        echo "Pulsa cualquier tecla para volver al menú..."
        read
      fi
    }}
  done
fi

menuentry "Configuración UEFI / BIOS Firmware" {{
  fwsetup
}}

menuentry "Reiniciar equipo" {{
  reboot
}}

menuentry "Apagar equipo" {{
  halt
}}
"""


def _run(cmd: list[str], dry_run: bool = False) -> None:
    if dry_run:
        return
    subprocess.run(cmd, check=True, env=system_env())


def create_multiboot_usb(
    device_path: str,
    data_fs: str = "exfat",
    label: str = "ANDROFUS_ISO",
    progress_cb: ProgressCallback | None = None,
    dry_run: bool = False,
) -> dict[str, object]:
    """Initialize a USB drive with GPT + BIOS Boot + EFI GRUB2 + Multi-ISO data partition."""
    fs_low = data_fs.lower()
    if fs_low not in {"exfat", "fat32", "ntfs", "ext4"}:
        raise ValueError(f"Sistema de archivos no soportado para MultiBoot: {data_fs}")

    clean_label = "".join(ch for ch in label.upper() if ch.isalnum() or ch in {"_", "-"})[:11] or "ANDROFUS"
    has_efi_grub = os.path.isdir("/usr/lib/grub/x86_64-efi")
    has_bios_grub = os.path.isdir("/usr/lib/grub/i386-pc")

    if dry_run:
        for pct, msg in [
            (15.0, f"[DRY-RUN] Creando GPT (BIOS Boot + 64 MiB EFI + Datos {fs_low.upper()}) en {device_path}"),
            (45.0, f"[DRY-RUN] Formateando partición EFI y datos ({clean_label})"),
            (75.0, f"[DRY-RUN] Instalando GRUB2 (UEFI={has_efi_grub}, BIOS={has_bios_grub})"),
            (100.0, "[DRY-RUN] Androy MultiBoot USB simulado correctamente."),
        ]:
            if progress_cb:
                progress_cb(pct, msg, 0.0)
        return {
            "dry_run": True,
            "data_fs": fs_low,
            "label": clean_label,
            "uefi_installed": has_efi_grub,
            "bios_installed": has_bios_grub,
        }

    dev = validate_target_device(device_path)
    if dev.size_bytes < 512 * 1024 * 1024:
        raise ValueError("Se requiere una memoria USB de al menos 512 MiB para MultiBoot.")

    unmount_device_partitions(device_path, dry_run=False)

    if progress_cb:
        progress_cb(10.0, f"Creando particiones MultiBoot GPT en {device_path}...", 0.0)

    _run(["wipefs", "-a", device_path])
    _run(["parted", "-s", device_path, "mklabel", "gpt"])
    # Part 1: 2 MiB BIOS Boot partition (for Legacy BIOS GRUB on GPT)
    _run(["parted", "-s", device_path, "mkpart", "bios_grub", "1MiB", "3MiB"])
    _run(["parted", "-s", device_path, "set", "1", "bios_grub", "on"])
    # Part 2: 64 MiB EFI System Partition
    _run(["parted", "-s", device_path, "mkpart", "ANDROFUS_EFI", "fat32", "3MiB", "67MiB"])
    _run(["parted", "-s", device_path, "set", "2", "esp", "on"])
    # Part 3: Remaining space for ISOs
    _run(["parted", "-s", device_path, "mkpart", clean_label, "67MiB", "100%"])
    _run(["udevadm", "settle"])

    efi_part = partition_path(device_path, 2)
    data_part = partition_path(device_path, 3)

    if progress_cb:
        progress_cb(30.0, f"Formateando EFI ({efi_part}) y datos {fs_low.upper()} ({data_part})...", 0.0)

    _run(["mkfs.fat", "-F", "32", "-n", "ANDROFUS_EFI", efi_part])
    if fs_low == "exfat":
        _run(["mkfs.exfat", "-L", clean_label, data_part])
    elif fs_low == "fat32":
        _run(["mkfs.fat", "-F", "32", "-n", clean_label, data_part])
    elif fs_low == "ntfs":
        _run(["mkfs.ntfs", "-Q", "-L", clean_label, data_part])
    elif fs_low == "ext4":
        _run(["mkfs.ext4", "-F", "-L", clean_label, data_part])

    uefi_ok = False
    bios_ok = False

    with tempfile.TemporaryDirectory(prefix="androfus-mb-") as tmp_dir:
        efi_mnt = os.path.join(tmp_dir, "efi")
        data_mnt = os.path.join(tmp_dir, "data")
        os.makedirs(efi_mnt)
        os.makedirs(data_mnt)
        try:
            _run(["mount", efi_part, efi_mnt])
            _run(["mount", data_part, data_mnt])

            boot_dir = os.path.join(efi_mnt, "boot")
            grub_dir = os.path.join(boot_dir, "grub")
            os.makedirs(grub_dir, exist_ok=True)
            os.makedirs(os.path.join(data_mnt, "isos"), exist_ok=True)

            if has_efi_grub and shutil.which("grub-install", path=system_env()["PATH"]):
                if progress_cb:
                    progress_cb(55.0, "Instalando GRUB2 UEFI (x86_64-efi)...", 0.0)
                _run([
                    "grub-install",
                    "--target=x86_64-efi",
                    f"--efi-directory={efi_mnt}",
                    f"--boot-directory={boot_dir}",
                    "--removable",
                    "--no-nvram",
                    "--recheck",
                ])
                uefi_ok = True

            if has_bios_grub and shutil.which("grub-install", path=system_env()["PATH"]):
                if progress_cb:
                    progress_cb(75.0, "Instalando GRUB2 Legacy BIOS (i386-pc)...", 0.0)
                _run([
                    "grub-install",
                    "--target=i386-pc",
                    f"--boot-directory={boot_dir}",
                    "--recheck",
                    device_path,
                ])
                bios_ok = True

            if progress_cb:
                progress_cb(88.0, "Generando menú dinámico grub.cfg...", 0.0)

            cfg_text = generate_grub_cfg(clean_label)
            with open(os.path.join(grub_dir, "grub.cfg"), "w", encoding="utf-8") as fh:
                fh.write(cfg_text)

            readme_path = os.path.join(data_mnt, "isos", "LEEME_ANDROFUS.txt")
            with open(readme_path, "w", encoding="utf-8") as fh:
                fh.write(
                    "Copia tus archivos .iso dentro de esta carpeta /isos/.\n"
                    "Androfus MultiBoot los detectará automáticamente al arrancar el PC desde este USB.\n"
                )

            _run(["sync"])
        finally:
            subprocess.run(["umount", data_mnt], check=False, env=system_env())
            subprocess.run(["umount", efi_mnt], check=False, env=system_env())

    if progress_cb:
        modes = ", ".join(m for m, ok in [("UEFI", uefi_ok), ("BIOS", bios_ok)] if ok) or "solo particiones"
        progress_cb(100.0, f"MultiBoot listo ({modes}). Copia ISOs en /isos/.", 0.0)

    return {
        "dry_run": False,
        "data_fs": fs_low,
        "label": clean_label,
        "uefi_installed": uefi_ok,
        "bios_installed": bios_ok,
    }


def list_multiboot_isos(mountpoint: str) -> list[tuple[str, int]]:
    """List `.iso` files present in `<mountpoint>/isos`."""
    isos_dir = os.path.join(mountpoint, "isos")
    if not os.path.isdir(isos_dir):
        return []
    found: list[tuple[str, int]] = []
    for entry in sorted(os.listdir(isos_dir)):
        if entry.lower().endswith(".iso"):
            full = os.path.join(isos_dir, entry)
            if os.path.isfile(full):
                found.append((entry, os.path.getsize(full)))
    return found


def copy_iso_to_multiboot(
    iso_path: str,
    mountpoint: str,
    progress_cb: ProgressCallback | None = None,
    chunk_size: int = 4 * 1024 * 1024,
) -> str:
    """Copy an ISO into `<mountpoint>/isos/` with live progress."""
    isos_dir = os.path.join(mountpoint, "isos")
    os.makedirs(isos_dir, exist_ok=True)
    dst_path = os.path.join(isos_dir, os.path.basename(iso_path))
    total = os.path.getsize(iso_path)
    copied = 0
    started = time.monotonic()

    with open(iso_path, "rb") as src, open(dst_path, "wb") as dst:
        while True:
            buf = src.read(chunk_size)
            if not buf:
                break
            dst.write(buf)
            copied += len(buf)
            if progress_cb and total > 0:
                elapsed = max(time.monotonic() - started, 0.001)
                speed = (copied / (1024 * 1024)) / elapsed
                progress_cb(
                    (copied / total) * 100.0,
                    f"Copiando {format_bytes(copied)} / {format_bytes(total)} ({speed:.1f} MiB/s)",
                    speed,
                )
        dst.flush()
        os.fsync(dst.fileno())
    return dst_path
