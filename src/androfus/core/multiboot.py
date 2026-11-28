"""Androy MultiBoot USB Studio — GRUB2 UEFI+BIOS, Ventoy integration, categories & per-ISO persistence."""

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
from androfus.core.iso import inspect_image

ProgressCallback = Callable[[float, str, float], None]
MULTIBOOT_CATEGORIES = ("Linux", "Windows", "Rescue", "Tools")


def detect_ventoy() -> str | None:
    """Detect Ventoy CLI (`ventoy` or `Ventoy2Disk.sh`) on the host."""
    env_path = system_env()["PATH"]
    for name in ("ventoy", "Ventoy2Disk.sh", "ventoy-2disk"):
        found = shutil.which(name, path=env_path)
        if found:
            return found
    for path in ("/opt/ventoy/Ventoy2Disk.sh", "/usr/share/ventoy/Ventoy2Disk.sh"):
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return None


def validate_multiboot_iso(iso_path: str) -> tuple[bool, str]:
    """Validate whether an ISO image is readable and MultiBoot-compatible."""
    if not os.path.isfile(iso_path):
        return False, "Archivo ISO no encontrado."
    if not iso_path.lower().endswith(".iso"):
        return False, "MultiBoot requiere archivos .iso estándar."
    info = inspect_image(iso_path)
    if info.kind in {"linux", "rescue"}:
        return True, f"Compatible con MultiBoot ({info.os_family})"
    if info.kind == "windows":
        return True, "ISO de Windows detectada (recomendado Ventoy o perfil cadena EFI)"
    return True, f"ISO genérica detectada ({info.summary}) — usará loopback/chainload"


def generate_grub_cfg(
    data_label: str = "ANDROFUS_ISO",
    menu_title: str = "Androfus MultiBoot Studio",
    timeout: int = 15,
    categories: tuple[str, ...] = MULTIBOOT_CATEGORIES,
) -> str:
    """Generate a customizable GRUB2 config with categorized ISO folders & per-ISO persistence."""
    t_out = max(1, min(120, int(timeout)))
    cat_blocks: list[str] = []
    for cat in categories:
        cat_blocks.append(
            f"""
  submenu "[ {cat} ]" {{
    for isofile in ($isopart)/isos/{cat}/*.iso ($isopart)/isos/{cat}/*.ISO; do
      if [ ! -e "$isofile" ]; then continue; fi
      regexp --set=isoname '^\\([^)]+\\)/isos/{cat}/(.+)$' "$isofile"
      menuentry "{cat}: $isoname" "$isofile" "$isoname" "{cat}" {{
        set iso="$2"
        set name="$3"
        set catdir="$4"
        set isopath="/isos/$catdir/$name"
        set pers_opt=""
        if [ -f ($isopart)/persistence/"$name".dat ]; then
          set pers_opt="persistent"
        fi
        loopback loop "$iso"
        if [ -f (loop)/casper/vmlinuz ]; then
          linux (loop)/casper/vmlinuz boot=casper iso-scan/filename="$isopath" $pers_opt quiet splash ---
          if [ -f (loop)/casper/initrd ]; then initrd (loop)/casper/initrd; elif [ -f (loop)/casper/initrd.lz ]; then initrd (loop)/casper/initrd.lz; fi
        elif [ -f (loop)/live/vmlinuz ]; then
          linux (loop)/live/vmlinuz boot=live findiso="$isopath" $pers_opt components quiet splash
          initrd (loop)/live/initrd.img
        elif [ -f (loop)/arch/boot/x86_64/vmlinuz-linux ]; then
          linux (loop)/arch/boot/x86_64/vmlinuz-linux img_dev="/dev/disk/by-label/{data_label}" img_loop="$isopath" earlymodules=loop
          initrd (loop)/arch/boot/x86_64/initramfs-linux.img
        elif [ -f (loop)/boot/grub/loopback.cfg ]; then
          set iso_path="$isopath"; export iso_path; configfile (loop)/boot/grub/loopback.cfg
        elif [ -f (loop)/boot/grub/grub.cfg ]; then
          set iso_path="$isopath"; export iso_path; configfile (loop)/boot/grub/grub.cfg
        else
          echo "Perfil no detectado para $name"; read
        fi
      }}
    done
  }}"""
        )

    joined_cats = "\n".join(cat_blocks)
    return f"""# {menu_title} — GRUB2 Dynamic Configuration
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

set timeout={t_out}
set default=0
set menu_color_normal=white/black
set menu_color_highlight=black/green

search --no-floppy --set=isopart --label "{data_label}"

menuentry "=== {menu_title} ===" {{
  true
}}

if [ -n "$isopart" ]; then
  for isofile in ($isopart)/isos/*.iso ($isopart)/isos/*.ISO; do
    if [ ! -e "$isofile" ]; then continue; fi
    regexp --set=isoname '^\\([^)]+\\)/isos/(.+)$' "$isofile"

    menuentry "ISO: $isoname" "$isofile" "$isoname" {{
      set iso="$2"
      set name="$3"
      set isopath="/isos/$name"
      set pers_opt=""
      if [ -f ($isopart)/persistence/"$name".dat ]; then
        set pers_opt="persistent"
      fi
      loopback loop "$iso"

      # Ubuntu / Mint / Pop!_OS / Casper Live ISOs
      if [ -f (loop)/casper/vmlinuz ]; then
        linux (loop)/casper/vmlinuz boot=casper iso-scan/filename="$isopath" $pers_opt quiet splash ---
        if [ -f (loop)/casper/initrd ]; then
          initrd (loop)/casper/initrd
        elif [ -f (loop)/casper/initrd.lz ]; then
          initrd (loop)/casper/initrd.lz
        fi
      # Debian / Kali / Tails / Clonezilla Live ISOs
      elif [ -f (loop)/live/vmlinuz ]; then
        linux (loop)/live/vmlinuz boot=live findiso="$isopath" $pers_opt components quiet splash
        initrd (loop)/live/initrd.img
      # Arch / EndeavourOS / Manjaro
      elif [ -f (loop)/arch/boot/x86_64/vmlinuz-linux ]; then
        linux (loop)/arch/boot/x86_64/vmlinuz-linux img_dev="/dev/disk/by-label/{data_label}" img_loop="$isopath" earlymodules=loop
        initrd (loop)/arch/boot/x86_64/initramfs-linux.img
      # Fedora / RHEL / Rocky Workstation Live
      elif [ -f (loop)/images/pxeboot/vmlinuz ]; then
        linux (loop)/images/pxeboot/vmlinuz root=live:CDLABEL=Fedora iso-scan/filename="$isopath" rd.live.image quiet
        initrd (loop)/images/pxeboot/initrd.img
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
{joined_cats}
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
    menu_title: str = "Androfus MultiBoot Studio",
    timeout: int = 15,
    progress_cb: ProgressCallback | None = None,
    dry_run: bool = False,
) -> dict[str, object]:
    """Initialize a USB drive with GPT + BIOS Boot + EFI GRUB2 + categorized /isos/ & /persistence/."""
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
    _run(["parted", "-s", device_path, "mkpart", "bios_grub", "1MiB", "3MiB"])
    _run(["parted", "-s", device_path, "set", "1", "bios_grub", "on"])
    _run(["parted", "-s", device_path, "mkpart", "ANDROFUS_EFI", "fat32", "3MiB", "67MiB"])
    _run(["parted", "-s", device_path, "set", "2", "esp", "on"])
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
            os.makedirs(os.path.join(data_mnt, "persistence"), exist_ok=True)
            for cat in MULTIBOOT_CATEGORIES:
                os.makedirs(os.path.join(data_mnt, "isos", cat), exist_ok=True)

            if has_efi_grub and shutil.which("grub-install", path=system_env()["PATH"]):
                if progress_cb:
                    progress_cb(55.0, "Instalando GRUB2 UEFI (x86_64-efi)...", 0.0)
                _run([
                    "grub-install", "--target=x86_64-efi", f"--efi-directory={efi_mnt}",
                    f"--boot-directory={boot_dir}", "--removable", "--no-nvram", "--recheck",
                ])
                uefi_ok = True

            if has_bios_grub and shutil.which("grub-install", path=system_env()["PATH"]):
                if progress_cb:
                    progress_cb(75.0, "Instalando GRUB2 Legacy BIOS (i386-pc)...", 0.0)
                _run([
                    "grub-install", "--target=i386-pc", f"--boot-directory={boot_dir}",
                    "--recheck", device_path,
                ])
                bios_ok = True

            if progress_cb:
                progress_cb(88.0, "Generando menú dinámico grub.cfg...", 0.0)

            with open(os.path.join(grub_dir, "grub.cfg"), "w", encoding="utf-8") as fh:
                fh.write(generate_grub_cfg(clean_label, menu_title=menu_title, timeout=timeout))

            with open(os.path.join(data_mnt, "isos", "LEEME_ANDROFUS.txt"), "w", encoding="utf-8") as fh:
                fh.write(
                    "Copia tus .iso dentro de /isos/ o en subcarpetas (/isos/Linux/, /isos/Rescue/, etc.).\n"
                )
            _run(["sync"])
        finally:
            subprocess.run(["umount", data_mnt], check=False, env=system_env())
            subprocess.run(["umount", efi_mnt], check=False, env=system_env())

    if progress_cb:
        modes = ", ".join(m for m, ok in [("UEFI", uefi_ok), ("BIOS", bios_ok)] if ok) or "solo particiones"
        progress_cb(100.0, f"MultiBoot listo ({modes}).", 0.0)

    return {
        "dry_run": False,
        "data_fs": fs_low,
        "label": clean_label,
        "uefi_installed": uefi_ok,
        "bios_installed": bios_ok,
    }


def update_multiboot_bootloader(
    device_path: str,
    menu_title: str = "Androfus MultiBoot Studio",
    timeout: int = 15,
    label: str = "ANDROFUS_ISO",
    dry_run: bool = False,
) -> dict[str, object]:
    """Refresh GRUB2 & update `grub.cfg` on an existing MultiBoot USB without erasing `/isos/`."""
    if dry_run:
        return {"dry_run": True, "device": device_path, "menu_title": menu_title, "timeout": timeout}

    validate_target_device(device_path)
    unmount_device_partitions(device_path)
    efi_part = partition_path(device_path, 2)
    with tempfile.TemporaryDirectory(prefix="androfus-mb-upd-") as efi_mnt:
        _run(["mount", efi_part, efi_mnt])
        try:
            boot_dir = os.path.join(efi_mnt, "boot")
            grub_dir = os.path.join(boot_dir, "grub")
            os.makedirs(grub_dir, exist_ok=True)
            if os.path.isdir("/usr/lib/grub/x86_64-efi"):
                _run(["grub-install", "--target=x86_64-efi", f"--efi-directory={efi_mnt}", f"--boot-directory={boot_dir}", "--removable", "--no-nvram", "--recheck"])
            if os.path.isdir("/usr/lib/grub/i386-pc"):
                _run(["grub-install", "--target=i386-pc", f"--boot-directory={boot_dir}", "--recheck", device_path])
            with open(os.path.join(grub_dir, "grub.cfg"), "w", encoding="utf-8") as fh:
                fh.write(generate_grub_cfg(label, menu_title=menu_title, timeout=timeout))
            _run(["sync"])
        finally:
            subprocess.run(["umount", efi_mnt], check=False, env=system_env())
    return {"dry_run": False, "device": device_path, "updated": True}


def install_ventoy_multiboot(device_path: str, dry_run: bool = False) -> dict[str, object]:
    """Install or update Ventoy on a removable USB drive when `Ventoy2Disk.sh` is available."""
    ventoy_bin = detect_ventoy()
    if dry_run:
        return {"dry_run": True, "ventoy": ventoy_bin or "not-installed", "device": device_path}
    if not ventoy_bin:
        raise FileNotFoundError("Ventoy no está instalado en el sistema (usa GRUB2 integrado o instala Ventoy2Disk.sh).")
    validate_target_device(device_path)
    unmount_device_partitions(device_path)
    subprocess.run([ventoy_bin, "-i", "-g", device_path], input="y\ny\n", text=True, check=True, env=system_env())
    return {"dry_run": False, "ventoy": ventoy_bin, "device": device_path}


def create_distro_persistence_file(
    mountpoint: str,
    iso_name: str,
    size_mb: int = 512,
    dry_run: bool = False,
) -> dict[str, object]:
    """Create an independent ext4 `.dat` persistence file for a specific ISO on MultiBoot."""
    clean_iso = os.path.basename(iso_name)
    pers_dir = os.path.join(mountpoint, "persistence")
    dat_path = os.path.join(pers_dir, f"{clean_iso}.dat")
    if dry_run:
        return {"dry_run": True, "path": dat_path, "size_mb": size_mb}
    os.makedirs(pers_dir, exist_ok=True)
    mb = max(32, min(16384, int(size_mb)))
    with open(dat_path, "wb") as fh:
        fh.truncate(mb * 1024 * 1024)
    subprocess.run(["mkfs.ext4", "-F", "-L", "casper-rw", dat_path], check=True, env=system_env())
    return {"dry_run": False, "path": dat_path, "size_mb": mb}


def list_multiboot_isos(mountpoint: str) -> list[tuple[str, int]]:
    """List `.iso` files present in `<mountpoint>/isos` and category subfolders."""
    isos_dir = os.path.join(mountpoint, "isos")
    if not os.path.isdir(isos_dir):
        return []
    found: list[tuple[str, int]] = []
    for root, _dirs, files in os.walk(isos_dir):
        for entry in sorted(files):
            if entry.lower().endswith(".iso"):
                full = os.path.join(root, entry)
                rel = os.path.relpath(full, isos_dir)
                if os.path.isfile(full):
                    found.append((rel, os.path.getsize(full)))
    return sorted(found, key=lambda x: x[0])


def copy_iso_to_multiboot(
    iso_path: str,
    mountpoint: str,
    category: str = "",
    progress_cb: ProgressCallback | None = None,
    chunk_size: int = 4 * 1024 * 1024,
) -> str:
    """Copy an ISO into `<mountpoint>/isos/[category]/` with live progress."""
    isos_dir = os.path.join(mountpoint, "isos", category) if category else os.path.join(mountpoint, "isos")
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


def remove_multiboot_iso(mountpoint: str, rel_iso_path: str) -> bool:
    """Safely delete an ISO file inside `<mountpoint>/isos`, guarding against path traversal."""
    isos_root = os.path.abspath(os.path.join(mountpoint, "isos"))
    target = os.path.abspath(os.path.join(isos_root, rel_iso_path))
    if not target.startswith(isos_root + os.sep):
        raise ValueError(f"Ruta de ISO inválida fuera de /isos: {rel_iso_path}")
    if os.path.isfile(target):
        os.remove(target)
        return True
    return False

