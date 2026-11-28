"""Androy MultiBoot Studio view — Initialize GRUB2 UEFI+BIOS Multi-ISO USB & manage ISOs."""

from __future__ import annotations

import os
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from androfus.core.disks import format_bytes  # noqa: E402
from androfus.core.multiboot import (  # noqa: E402
    copy_iso_to_multiboot,
    generate_grub_cfg,
    list_multiboot_isos,
)
from androfus.core.privileged import run_privileged_helper  # noqa: E402
from androfus.ui.widgets import (  # noqa: E402
    ConsoleProgressBox,
    UsbSelectorGroup,
    confirm_destructive_action,
)


class MultiBootView(Gtk.ScrolledWindow):
    """Tab for creating & managing Androy MultiBoot USB drives."""

    def __init__(self, get_window) -> None:
        super().__init__(vexpand=True, hexpand=True)
        self._get_window = get_window
        self._busy = False

        clamp = Adw.Clamp(maximum_size=820, margin_top=18, margin_bottom=24, margin_start=16, margin_end=16)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        clamp.set_child(root)
        self.set_child(clamp)

        # Bootloader availability status
        has_uefi = os.path.isdir("/usr/lib/grub/x86_64-efi")
        has_bios = os.path.isdir("/usr/lib/grub/i386-pc")
        status_group = Adw.PreferencesGroup(title="Androy MultiBoot (Multi-ISO en un solo USB)")
        status_row = Adw.ActionRow(
            title="Motores GRUB2 detectados en el sistema",
            subtitle=f"UEFI (x86_64-efi): {'Disponible' if has_uefi else 'Falta grub-efi-amd64-bin'}  •  "
            f"Legacy BIOS (i386-pc): {'Disponible' if has_bios else 'Instala grub-pc-bin para BIOS'}",
        )
        badge = Gtk.Label(label="UEFI + BIOS" if (has_uefi and has_bios) else ("UEFI" if has_uefi else "Parcial"))
        badge.set_valign(Gtk.Align.CENTER)
        badge.add_css_class("androfus-badge" if has_uefi else "androfus-warn-badge")
        status_row.add_suffix(badge)
        status_group.add(status_row)
        root.append(status_group)

        # USB Picker
        self.usb_group = UsbSelectorGroup(title="1. Selecciona la memoria USB")
        self.usb_group.combo_row.connect("notify::selected", lambda *_: self._refresh_mounted_isos())
        root.append(self.usb_group)

        # Initialize MultiBoot group
        init_group = Adw.PreferencesGroup(title="2. Inicializar USB como Androy MultiBoot")
        self.fs_row = Adw.ComboRow(
            title="Sistema de archivos para la partición de ISOs",
            subtitle="exFAT permite ISOs de más de 4 GiB (Windows 11, Fedora, etc.)",
            model=Gtk.StringList.new(["exFAT (Recomendado, > 4 GiB)", "FAT32", "NTFS", "ext4"]),
        )
        init_group.add(self.fs_row)

        self.label_row = Adw.EntryRow(title="Etiqueta de partición de datos")
        self.label_row.set_text("ANDROFUS_ISO")
        init_group.add(self.label_row)

        self.dry_run_row = Adw.SwitchRow(
            title="Modo simulación (--dry-run)",
            subtitle="Simula la creación del MultiBoot sin tocar el USB",
            active=False,
        )
        init_group.add(self.dry_run_row)
        root.append(init_group)

        btn_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10, halign=Gtk.Align.END)
        preview_btn = Gtk.Button(label="Ver grub.cfg")
        preview_btn.connect("clicked", self._on_preview_grub)
        self.init_btn = Gtk.Button(label="Crear USB MultiBoot")
        self.init_btn.add_css_class("suggested-action")
        self.init_btn.add_css_class("pill")
        self.init_btn.connect("clicked", self._on_create_multiboot)
        btn_box.append(preview_btn)
        btn_box.append(self.init_btn)
        root.append(btn_box)

        # ISO library manager on mounted USB
        self.iso_mgr_group = Adw.PreferencesGroup(
            title="3. Gestor de ISOs en el USB montado (/isos/)",
            description="Si tu USB MultiBoot ya está montado, añade o elimina ISOs sin volver a formatear.",
        )
        add_iso_btn = Gtk.Button(label="Añadir ISO al USB…")
        add_iso_btn.add_css_class("suggested-action")
        add_iso_btn.connect("clicked", self._on_add_iso_to_usb)
        self.iso_mgr_group.set_header_suffix(add_iso_btn)

        self._iso_rows: list[Gtk.Widget] = []
        root.append(self.iso_mgr_group)
        self._refresh_mounted_isos()

        # Progress console
        self.console = ConsoleProgressBox(title="Registro MultiBoot")
        root.append(self.console)

    def _active_mountpoint(self) -> str | None:
        dev = self.usb_group.get_selected_device()
        if dev is None:
            return None
        for part in dev.partitions:
            for mp in part.mountpoints:
                if mp and os.path.isdir(mp):
                    if os.path.isdir(os.path.join(mp, "isos")):
                        return mp
        mounts = dev.active_mountpoints
        return mounts[0] if mounts else None

    def _refresh_mounted_isos(self) -> None:
        for row in self._iso_rows:
            self.iso_mgr_group.remove(row)
        self._iso_rows.clear()

        mp = self._active_mountpoint()
        if not mp:
            empty = Adw.ActionRow(
                title="USB MultiBoot no montado",
                subtitle="Conecta y monta un USB MultiBoot para gestionar su carpeta /isos/.",
            )
            self.iso_mgr_group.add(empty)
            self._iso_rows.append(empty)
            return

        isos = list_multiboot_isos(mp)
        if not isos:
            empty = Adw.ActionRow(
                title=f"Carpeta /isos/ vacía en {mp}",
                subtitle="Pulsa «Añadir ISO al USB…» para copiar imágenes Linux o discos de rescate.",
            )
            self.iso_mgr_group.add(empty)
            self._iso_rows.append(empty)
            return

        for fname, size_bytes in isos:
            row = Adw.ActionRow(title=fname, subtitle=format_bytes(size_bytes))
            del_btn = Gtk.Button.new_from_icon_name("user-trash-symbolic")
            del_btn.set_valign(Gtk.Align.CENTER)
            del_btn.add_css_class("flat")
            del_btn.set_tooltip_text("Eliminar ISO del USB")
            full_path = os.path.join(mp, "isos", fname)
            del_btn.connect("clicked", lambda _b, p=full_path: self._delete_iso(p))
            row.add_suffix(del_btn)
            self.iso_mgr_group.add(row)
            self._iso_rows.append(row)

    def _delete_iso(self, full_path: str) -> None:
        try:
            os.remove(full_path)
            self.console.append_line(f"[OK] Eliminada ISO: {os.path.basename(full_path)}")
        except OSError as exc:
            self.console.append_line(f"[ERROR] No se pudo eliminar: {exc}")
        self._refresh_mounted_isos()

    def _on_add_iso_to_usb(self, *_args) -> None:
        mp = self._active_mountpoint()
        if not mp:
            self.console.append_line("[AVISO] Monta primero la partición de datos del USB MultiBoot.")
            return
        dialog = Gtk.FileDialog(title="Seleccionar ISO para añadir al USB MultiBoot")
        dialog.open(self._get_window(), None, lambda d, res: self._handle_copy_iso(d, res, mp))

    def _handle_copy_iso(self, dialog: Gtk.FileDialog, res: Gio.AsyncResult, mountpoint: str) -> None:
        try:
            gfile = dialog.open_finish(res)
        except GLib.Error:
            return
        if gfile is None or not gfile.get_path():
            return
        src_path = gfile.get_path()
        self.console.clear()
        self.console.append_line(f"Copiando {os.path.basename(src_path)} a {mountpoint}/isos/…")

        def _worker() -> None:
            try:
                copy_iso_to_multiboot(src_path, mountpoint, progress_cb=self.console.set_progress)
                self.console.set_progress(100.0, "ISO añadida al USB MultiBoot.", 0.0)
                self.console.append_line("[OK] Copia completada.")
            except Exception as exc:  # noqa: BLE001
                self.console.append_line(f"[ERROR] {exc}")
            GLib.idle_add(self._refresh_mounted_isos)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_preview_grub(self, *_args) -> None:
        label = self.label_row.get_text().strip() or "ANDROFUS_ISO"
        self.console.clear()
        self.console.append_line("=== Vista previa de /boot/grub/grub.cfg ===")
        for line in generate_grub_cfg(label).splitlines():
            self.console.append_line(line)

    def _on_create_multiboot(self, *_args) -> None:
        if self._busy:
            return
        dry_run = self.dry_run_row.get_active()
        dev = self.usb_group.get_selected_device()
        if dev is None and not dry_run:
            self.console.append_line("[AVISO] Conecta una memoria USB primero.")
            return
        dev_path = dev.path if dev else "/dev/sdX_simulado"
        dev_desc = dev.display_name if dev else "Simulación (--dry-run)"

        if dry_run:
            self._start_create(dev_path, dry_run=True)
            return

        confirm_destructive_action(
            self._get_window(),
            "¿Inicializar USB como Androy MultiBoot?",
            f"Se borrarán todas las particiones de {dev_desc} para crear EFI GRUB2 + partición de ISOs.",
            "Crear MultiBoot",
            lambda: self._start_create(dev_path, dry_run=False),
        )

    def _start_create(self, device_path: str, dry_run: bool) -> None:
        self._busy = True
        self.init_btn.set_sensitive(False)
        self.console.clear()

        fs_choices = ["exfat", "fat32", "ntfs", "ext4"]
        fs = fs_choices[self.fs_row.get_selected()]
        label = self.label_row.get_text().strip() or "ANDROFUS_ISO"
        args = ["create-multiboot", "--device", device_path, "--fs", fs, "--label", label]
        if dry_run:
            args.append("--dry-run")

        self.console.append_line(f"$ androfus-helper {' '.join(args)}")

        def _worker() -> None:
            def _on_event(ev: dict) -> None:
                if ev.get("type") == "progress":
                    self.console.set_progress(
                        float(ev.get("percent", 0.0)),
                        str(ev.get("message", "")),
                        float(ev.get("speed_mb_s", 0.0)),
                    )
                    self.console.append_line(f"[{ev.get('percent', 0):.0f}%] {ev.get('message', '')}")

            code, result, err = run_privileged_helper(args, on_event=_on_event)
            if code == 0 and result and result.get("ok"):
                self.console.set_progress(100.0, "USB Androy MultiBoot listo.", 0.0)
                self.console.append_line("[OK] MultiBoot creado correctamente.")
            else:
                self.console.set_progress(0.0, f"Error (código {code})", 0.0)
                self.console.append_line(f"[ERROR] {err}")
            GLib.idle_add(self._finish_create)

        threading.Thread(target=_worker, daemon=True).start()

    def _finish_create(self) -> bool:
        self._busy = False
        self.init_btn.set_sensitive(True)
        self.usb_group.refresh()
        self._refresh_mounted_isos()
        return False
