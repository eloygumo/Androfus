"""Module 8: Recovery & Repair view (File Signature Carving, Lost Partitions, FS/GPT/MBR Repair & Reports)."""

from __future__ import annotations

import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from androfus.core.privileged import run_privileged_helper  # noqa: E402
from androfus.core.recovery_lab import (  # noqa: E402
    CarvedFile,
    carve_recoverable_files,
    export_recovery_report,
    scan_lost_partitions,
)
from androfus.ui.widgets import ConsoleProgressBox, UsbSelectorGroup, confirm_destructive_action  # noqa: E402


class RecoveryView(Gtk.ScrolledWindow):
    """Recuperación de archivos por firmas, particiones perdidas, reparación de FS/GPT/MBR e informes."""

    def __init__(self, get_window) -> None:
        super().__init__(vexpand=True, hexpand=True)
        self._get_window = get_window
        self._image_path: str | None = None
        self._last_carved: list[CarvedFile] = []
        self._last_parts: list[dict] = []

        clamp = Adw.Clamp(maximum_size=880, margin_top=18, margin_bottom=24, margin_start=16, margin_end=16)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        clamp.set_child(root)
        self.set_child(clamp)

        self.usb_group = UsbSelectorGroup(title="1. Unidad USB (o imagen de disco abajo)")
        root.append(self.usb_group)

        grp = Adw.PreferencesGroup(title="2. Recuperación de archivos y particiones (sobre .img o USB)")
        self.img_row = Adw.ActionRow(title="Imagen de disco .img (opcional)", subtitle="Analiza imágenes .img o la unidad USB")
        pick_img = Gtk.Button(label="Elegir .img…")
        pick_img.set_valign(Gtk.Align.CENTER)
        pick_img.connect("clicked", self._on_pick_img)
        self.img_row.add_suffix(pick_img)
        grp.add(self.img_row)

        carve_row = Adw.ActionRow(title="Carving por firmas (JPEG, PNG, PDF, ZIP, SQLite, ELF)")
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        box.set_valign(Gtk.Align.CENTER)
        b_prev = Gtk.Button(label="Previsualizar archivos")
        b_prev.add_css_class("suggested-action")
        b_prev.connect("clicked", self._on_preview_carve)
        b_ext = Gtk.Button(label="Extraer a carpeta…")
        b_ext.connect("clicked", self._on_extract_carve)
        b_part = Gtk.Button(label="Particiones perdidas")
        b_part.connect("clicked", self._on_scan_parts)
        b_rep = Gtk.Button(label="Exportar informe…")
        b_rep.connect("clicked", self._on_export_report)
        for b in (b_prev, b_ext, b_part, b_rep):
            box.append(b)
        carve_row.add_suffix(box)
        grp.add(carve_row)
        root.append(grp)

        rep_grp = Adw.PreferencesGroup(title="3. Reparación de sistemas de archivos y tablas (vía Polkit)")
        self.dry_row = Adw.SwitchRow(title="Modo simulación (--dry-run)", active=False)
        rep_grp.add(self.dry_row)

        rep_row = Adw.ActionRow(title="Reparación de emergencia")
        rbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        rbox.set_valign(Gtk.Align.CENTER)
        for lbl, cmd in [
            ("Reparar FS #1", "repair-fs"),
            ("Reparar GPT (sgdisk -e)", "repair-gpt"),
            ("Reparar firma MBR 0x55AA", "repair-mbr"),
        ]:
            b = Gtk.Button(label=lbl)
            b.connect("clicked", lambda _b, c=cmd: self._on_repair(c))
            rbox.append(b)
        rep_row.add_suffix(rbox)
        rep_grp.add(rep_row)
        root.append(rep_grp)

        self.console = ConsoleProgressBox(title="Resultados de recuperación y reparación")
        root.append(self.console)

    def _on_pick_img(self, *_args) -> None:
        dlg = Gtk.FileDialog(title="Seleccionar imagen .img para recuperación")
        dlg.open(self._get_window(), None, self._finish_img)

    def _finish_img(self, dlg: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
        try:
            gf = dlg.open_finish(res)
        except GLib.Error:
            return
        if gf and gf.get_path():
            self._image_path = gf.get_path()
            self.img_row.set_subtitle(self._image_path)

    def _on_preview_carve(self, *_args) -> None:
        if not self._image_path:
            self.console.append_line("[AVISO] Elige primero un archivo .img (creado con Clonado 1:1).")
            return
        src = self._image_path
        self.console.clear()

        def _worker() -> None:
            found = carve_recoverable_files(src, max_mb=64)
            self._last_carved = found
            self.console.append_line(f"Archivos recuperables detectados: {len(found)}")
            for f in found[:60]:
                self.console.append_line(f"  #{f.index:03d} [{f.kind}] {f.size_bytes} B @ 0x{f.offset:X}  hex={f.preview_hex[:16]}")
            self.console.set_progress(100.0, f"{len(found)} archivos encontrados", 0.0)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_extract_carve(self, *_args) -> None:
        if not self._image_path:
            self.console.append_line("[AVISO] Elige primero una imagen .img.")
            return
        dlg = Gtk.FileDialog(title="Elegir carpeta donde guardar archivos recuperados")
        dlg.select_folder(self._get_window(), None, self._do_extract)

    def _do_extract(self, dlg: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
        try:
            gf = dlg.select_folder_finish(res)
        except GLib.Error:
            return
        if not gf or not gf.get_path() or not self._image_path:
            return
        out_dir = gf.get_path()
        src = self._image_path
        self.console.clear()

        def _worker() -> None:
            found = carve_recoverable_files(src, max_mb=64, output_dir=out_dir)
            self._last_carved = found
            self.console.set_progress(100.0, f"Extraídos {len(found)} archivos en {out_dir}", 0.0)
            self.console.append_line(f"[OK] Guardados {len(found)} archivos en {out_dir}")

        threading.Thread(target=_worker, daemon=True).start()

    def _on_scan_parts(self, *_args) -> None:
        if not self._image_path:
            self.console.append_line("[AVISO] Elige primero una imagen .img.")
            return
        parts = scan_lost_partitions(self._image_path, max_mb=64)
        self._last_parts = parts
        self.console.clear()
        self.console.append_line(f"Firmas de particiones encontradas: {len(parts)}")
        for p in parts:
            self.console.append_line(f"  LBA {p['lba']} (0x{p['offset']:X}): {p['type']}")

    def _on_export_report(self, *_args) -> None:
        dlg = Gtk.FileDialog(title="Guardar informe de recuperación", initial_name="recovery_report.json")
        dlg.save(self._get_window(), None, self._do_save_rep)

    def _do_save_rep(self, dlg: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
        try:
            gf = dlg.save_finish(res)
        except GLib.Error:
            return
        if gf and gf.get_path():
            path = export_recovery_report(self._last_carved, self._last_parts, gf.get_path())
            self.console.append_line(f"[OK] Informe exportado en {path}")

    def _on_repair(self, cmd: str) -> None:
        dry = self.dry_row.get_active()
        dev = self.usb_group.get_selected_device()
        if not dev and not dry:
            self.console.append_line("[AVISO] Conecta una unidad USB.")
            return
        path = dev.path if dev else "/dev/sdX_sim"
        args = [cmd, "--device", path] + (["--dry-run"] if dry else [])
        if dry:
            self._run_helper(args)
            return
        confirm_destructive_action(self._get_window(), "Confirmar reparación", f"Ejecutará '{cmd}' sobre {path}.", "Reparar", lambda: self._run_helper(args))

    def _run_helper(self, args: list[str]) -> None:
        self.console.clear()

        def _worker() -> None:
            code, res, err = run_privileged_helper(args)
            self.console.append_line(f"[OK] {res.get('data')}" if code == 0 and res else f"[ERROR] {err}")

        threading.Thread(target=_worker, daemon=True).start()
