"""Module 2: MultiBoot view (GRUB2 + Ventoy, customization, categories, persistence & bootloader update)."""

from __future__ import annotations

import os
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from androfus.core.disks import format_bytes  # noqa: E402
from androfus.core.multiboot import (  # noqa: E402
    MULTIBOOT_CATEGORIES,
    copy_iso_to_multiboot,
    create_distro_persistence_file,
    detect_ventoy,
    generate_grub_cfg,
    list_multiboot_isos,
    validate_multiboot_iso,
)
from androfus.core.privileged import run_privileged_helper  # noqa: E402
from androfus.ui.widgets import (  # noqa: E402
    ConsoleProgressBox,
    UsbSelectorGroup,
    confirm_destructive_action,
)


class MultiBootView(Gtk.ScrolledWindow):
    """MultiBoot USB: GRUB2 UEFI+BIOS, Ventoy integration, category folders & per-ISO persistence."""

    def __init__(self, get_window) -> None:
        super().__init__(vexpand=True, hexpand=True)
        self._get_window = get_window
        self._busy = False

        clamp = Adw.Clamp(maximum_size=860, margin_top=18, margin_bottom=24, margin_start=16, margin_end=16)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        clamp.set_child(root)
        self.set_child(clamp)

        has_uefi = os.path.isdir("/usr/lib/grub/x86_64-efi")
        has_bios = os.path.isdir("/usr/lib/grub/i386-pc")
        ventoy_path = detect_ventoy()

        status_group = Adw.PreferencesGroup(title="Motores MultiBoot disponibles")
        status_row = Adw.ActionRow(
            title="GRUB2 & Ventoy",
            subtitle=f"GRUB2 UEFI: {'Sí' if has_uefi else 'No'}  •  GRUB2 BIOS: {'Sí' if has_bios else 'No'}  •  "
            f"Ventoy: {ventoy_path or 'No detectado (opcional)'}",
        )
        status_group.add(status_row)
        root.append(status_group)

        self.usb_group = UsbSelectorGroup(title="1. Selecciona la memoria USB")
        self.usb_group.combo_row.connect("notify::selected", lambda *_: self._refresh_mounted_isos())
        root.append(self.usb_group)

        init_group = Adw.PreferencesGroup(title="2. Inicializar, personalizar o actualizar MultiBoot")
        self.engine_row = Adw.ComboRow(
            title="Gestor de arranque",
            model=Gtk.StringList.new(["GRUB2 Dual (UEFI + Legacy BIOS)", "Ventoy (si está instalado en el sistema)"]),
        )
        init_group.add(self.engine_row)

        self.fs_row = Adw.ComboRow(
            title="Sistema de archivos (partición de datos)",
            model=Gtk.StringList.new(["exFAT (Recomendado >4 GiB)", "FAT32", "NTFS", "ext4"]),
        )
        init_group.add(self.fs_row)

        self.label_row = Adw.EntryRow(title="Etiqueta de datos")
        self.label_row.set_text("ANDROFUS_ISO")
        init_group.add(self.label_row)

        self.title_row = Adw.EntryRow(title="Título personalizado del menú de arranque")
        self.title_row.set_text("Androfus MultiBoot Studio")
        init_group.add(self.title_row)

        self.timeout_row = Adw.EntryRow(title="Tiempo de espera del menú (segundos)")
        self.timeout_row.set_text("15")
        init_group.add(self.timeout_row)

        self.dry_run_row = Adw.SwitchRow(title="Modo simulación (--dry-run)", active=False)
        init_group.add(self.dry_run_row)
        root.append(init_group)

        btn_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8, halign=Gtk.Align.END)
        preview_btn = Gtk.Button(label="Vista previa grub.cfg")
        preview_btn.connect("clicked", self._on_preview_grub)
        upd_btn = Gtk.Button(label="Actualizar Gestor sin borrar ISOs")
        upd_btn.connect("clicked", self._on_update_bootloader)
        self.init_btn = Gtk.Button(label="Crear USB MultiBoot")
        self.init_btn.add_css_class("suggested-action")
        self.init_btn.connect("clicked", self._on_create_multiboot)
        btn_box.append(preview_btn)
        btn_box.append(upd_btn)
        btn_box.append(self.init_btn)
        root.append(btn_box)

        # ISO manager + categories + per-ISO persistence
        self.iso_mgr_group = Adw.PreferencesGroup(
            title="3. ISOs por categorías y persistencia independiente",
            description="Organiza tus ISOs en /isos/<Categoría>/ y crea archivos .dat de persistencia.",
        )
        hdr_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.cat_combo = Gtk.DropDown.new_from_strings(["Raíz /isos/", *MULTIBOOT_CATEGORIES])
        add_btn = Gtk.Button(label="Importar ISO (con validación)…")
        add_btn.add_css_class("suggested-action")
        add_btn.connect("clicked", self._on_add_iso)
        hdr_box.append(self.cat_combo)
        hdr_box.append(add_btn)
        self.iso_mgr_group.set_header_suffix(hdr_box)
        self._iso_rows: list[Gtk.Widget] = []
        root.append(self.iso_mgr_group)
        self._refresh_mounted_isos()

        self.console = ConsoleProgressBox(title="Registro MultiBoot")
        root.append(self.console)

    def _active_mountpoint(self) -> str | None:
        dev = self.usb_group.get_selected_device()
        if dev is None:
            return None
        for part in dev.partitions:
            for mp in part.mountpoints:
                if mp and os.path.isdir(os.path.join(mp, "isos")):
                    return mp
        mounts = dev.active_mountpoints
        return mounts[0] if mounts else None

    def _refresh_mounted_isos(self) -> None:
        for row in self._iso_rows:
            self.iso_mgr_group.remove(row)
        self._iso_rows.clear()
        mp = self._active_mountpoint()
        if not mp:
            r = Adw.ActionRow(title="USB MultiBoot no montado", subtitle="Monta un USB MultiBoot para gestionar sus ISOs y persistencia.")
            self.iso_mgr_group.add(r)
            self._iso_rows.append(r)
            return

        isos = list_multiboot_isos(mp)
        if not isos:
            r = Adw.ActionRow(title=f"Sin ISOs en {mp}/isos/", subtitle="Importa una ISO con el botón superior.")
            self.iso_mgr_group.add(r)
            self._iso_rows.append(r)
            return

        for rel_name, size_bytes in isos:
            row = Adw.ActionRow(title=rel_name, subtitle=format_bytes(size_bytes))
            pers_btn = Gtk.Button(label="Persistencia 512M")
            pers_btn.set_valign(Gtk.Align.CENTER)
            pers_btn.connect("clicked", lambda _b, n=rel_name, m=mp: self._create_pers(m, n))
            del_btn = Gtk.Button.new_from_icon_name("user-trash-symbolic")
            del_btn.set_valign(Gtk.Align.CENTER)
            del_btn.add_css_class("flat")
            del_btn.connect("clicked", lambda _b, p=os.path.join(mp, "isos", rel_name): self._delete_iso(p))
            row.add_suffix(pers_btn)
            row.add_suffix(del_btn)
            self.iso_mgr_group.add(row)
            self._iso_rows.append(row)

    def _create_pers(self, mountpoint: str, rel_name: str) -> None:
        self.console.clear()
        self.console.append_line(f"Creando archivo de persistencia para {rel_name}...")

        def _worker() -> None:
            try:
                res = create_distro_persistence_file(mountpoint, rel_name, size_mb=512)
                self.console.set_progress(100.0, "Persistencia creada.", 0.0)
                self.console.append_line(f"[OK] {res['path']}")
            except Exception as exc:  # noqa: BLE001
                self.console.append_line(f"[ERROR] {exc}")

        threading.Thread(target=_worker, daemon=True).start()

    def _delete_iso(self, full_path: str) -> None:
        try:
            os.remove(full_path)
            self.console.append_line(f"[OK] Eliminada ISO: {full_path}")
        except OSError as exc:
            self.console.append_line(f"[ERROR] {exc}")
        self._refresh_mounted_isos()

    def _on_add_iso(self, *_args) -> None:
        mp = self._active_mountpoint()
        if not mp:
            self.console.append_line("[AVISO] Monta primero la partición de datos del USB.")
            return
        dlg = Gtk.FileDialog(title="Seleccionar ISO para importar a MultiBoot")
        dlg.open(self._get_window(), None, lambda d, res: self._handle_import(d, res, mp))

    def _handle_import(self, dlg: Gtk.FileDialog, res: Gio.AsyncResult, mp: str) -> None:
        try:
            gf = dlg.open_finish(res)
        except GLib.Error:
            return
        if not gf or not gf.get_path():
            return
        src = gf.get_path()
        ok, msg = validate_multiboot_iso(src)
        self.console.clear()
        self.console.append_line(f"[VALIDACIÓN] {msg}")
        if not ok:
            return
        sel = self.cat_combo.get_selected()
        category = "" if sel == 0 else MULTIBOOT_CATEGORIES[sel - 1]

        def _worker() -> None:
            try:
                dst = copy_iso_to_multiboot(src, mp, category=category, progress_cb=self.console.set_progress)
                self.console.append_line(f"[OK] Importada en {dst}")
            except Exception as exc:  # noqa: BLE001
                self.console.append_line(f"[ERROR] {exc}")
            GLib.idle_add(self._refresh_mounted_isos)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_preview_grub(self, *_args) -> None:
        label = self.label_row.get_text().strip() or "ANDROFUS_ISO"
        title = self.title_row.get_text().strip() or "Androfus MultiBoot Studio"
        t_out = int(self.timeout_row.get_text().strip() or "15") if (self.timeout_row.get_text().strip().isdigit()) else 15
        self.console.clear()
        self.console.append_line(generate_grub_cfg(label, menu_title=title, timeout=t_out))

    def _on_update_bootloader(self, *_args) -> None:
        dry = self.dry_run_row.get_active()
        dev = self.usb_group.get_selected_device()
        if not dev and not dry:
            self.console.append_line("[AVISO] Conecta el USB MultiBoot.")
            return
        label = self.label_row.get_text().strip() or "ANDROFUS_ISO"
        title = self.title_row.get_text().strip() or "Androfus MultiBoot Studio"
        t_out = self.timeout_row.get_text().strip() or "15"
        args = ["multiboot-update", "--device", dev.path if dev else "/dev/sdX_sim", "--menu-title", title, "--timeout", t_out, "--label", label]
        if dry:
            args.append("--dry-run")
        self._run_helper(args)

    def _on_create_multiboot(self, *_args) -> None:
        if self._busy:
            return
        dry = self.dry_run_row.get_active()
        dev = self.usb_group.get_selected_device()
        if not dev and not dry:
            self.console.append_line("[AVISO] Conecta una memoria USB.")
            return
        dev_path = dev.path if dev else "/dev/sdX_sim"
        use_ventoy = self.engine_row.get_selected() == 1
        if use_ventoy:
            args = ["multiboot-ventoy", "--device", dev_path]
        else:
            fs = ["exfat", "fat32", "ntfs", "ext4"][self.fs_row.get_selected()]
            label = self.label_row.get_text().strip() or "ANDROFUS_ISO"
            title = self.title_row.get_text().strip() or "Androfus MultiBoot Studio"
            t_out = self.timeout_row.get_text().strip() or "15"
            args = ["create-multiboot", "--device", dev_path, "--fs", fs, "--label", label, "--menu-title", title, "--timeout", t_out]

        if dry:
            args.append("--dry-run")
            self._run_helper(args)
            return

        confirm_destructive_action(
            self._get_window(),
            "¿Inicializar USB como MultiBoot?",
            f"Se borrarán todos los datos en {dev.display_name}.",
            "Crear MultiBoot",
            lambda: self._run_helper(args),
        )

    def _run_helper(self, args: list[str]) -> None:
        self._busy = True
        self.init_btn.set_sensitive(False)
        self.console.clear()
        self.console.append_line(f"$ androfus-helper {' '.join(args)}")

        def _worker() -> None:
            def _ev(ev: dict) -> None:
                if ev.get("type") == "progress":
                    self.console.set_progress(float(ev.get("percent", 0)), str(ev.get("message", "")), float(ev.get("speed_mb_s", 0)))

            code, res, err = run_privileged_helper(args, on_event=_ev)
            if code == 0 and res and res.get("ok"):
                self.console.set_progress(100.0, "Operación completada.", 0.0)
                self.console.append_line(f"[OK] {res.get('data')}")
            else:
                self.console.append_line(f"[ERROR] {err}")
            GLib.idle_add(self._done)

        threading.Thread(target=_worker, daemon=True).start()

    def _done(self) -> bool:
        self._busy = False
        self.init_btn.set_sensitive(True)
        self.usb_group.refresh()
        self._refresh_mounted_isos()
        return False
