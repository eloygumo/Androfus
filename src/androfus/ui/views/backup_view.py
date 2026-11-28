"""Module 7: Cloning & Backup view (USB-to-USB, Partition, Full/Compressed IMG, Incremental, Resumable & PTable)."""

from __future__ import annotations

import os
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from androfus.core.backup_lab import incremental_file_backup  # noqa: E402
from androfus.core.image_tools import shrink_and_compress_image  # noqa: E402
from androfus.core.privileged import run_privileged_helper  # noqa: E402
from androfus.ui.widgets import ConsoleProgressBox, UsbSelectorGroup, confirm_destructive_action  # noqa: E402


class BackupView(Gtk.ScrolledWindow):
    """Clonado USB-a-USB, particiones, imágenes completas/comprimidas, rsync incremental, rescate reanudable y tablas."""

    def __init__(self, get_window) -> None:
        super().__init__(vexpand=True, hexpand=True)
        self._get_window = get_window

        clamp = Adw.Clamp(maximum_size=880, margin_top=18, margin_bottom=24, margin_start=16, margin_end=16)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        clamp.set_child(root)
        self.set_child(clamp)

        self.src_usb = UsbSelectorGroup(title="1. USB Origen (o único)")
        self.dst_usb = UsbSelectorGroup(title="2. USB Destino (para USB->USB o restauración)")
        root.append(self.src_usb)
        root.append(self.dst_usb)

        grp = Adw.PreferencesGroup(title="3. Clonado de unidades, imágenes y tablas de particiones")
        self.verify_row = Adw.SwitchRow(title="Verificar copia tras clonar (SHA-256)", active=True)
        grp.add(self.verify_row)
        self.dry_row = Adw.SwitchRow(title="Modo simulación (--dry-run)", active=False)
        grp.add(self.dry_row)

        row_u2u = Adw.ActionRow(title="Clonado directo USB -> USB o Partición -> Partición")
        box1 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        box1.set_valign(Gtk.Align.CENTER)
        b_u2u = Gtk.Button(label="Clonar USB -> USB")
        b_u2u.add_css_class("destructive-action")
        b_u2u.connect("clicked", self._on_u2u)
        b_p2p = Gtk.Button(label="Clonar Part #1 -> #1")
        b_p2p.connect("clicked", self._on_p2p)
        box1.append(b_u2u)
        box1.append(b_p2p)
        row_u2u.add_suffix(box1)
        grp.add(row_u2u)

        row_img = Adw.ActionRow(title="Imágenes completas (.img), comprimidas (.zst/.xz/.gz) y rescate reanudable")
        box2 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        box2.set_valign(Gtk.Align.CENTER)
        b_mkimg = Gtk.Button(label="Crear .img…")
        b_mkimg.add_css_class("suggested-action")
        b_mkimg.connect("clicked", self._on_create_img)
        b_res = Gtk.Button(label="Rescate c/ errores…")
        b_res.connect("clicked", self._on_rescue_clone)
        b_cmp = Gtk.Button(label="Comprimir .img…")
        b_cmp.connect("clicked", self._on_compress_img)
        box2.append(b_mkimg)
        box2.append(b_res)
        box2.append(b_cmp)
        row_img.add_suffix(box2)
        grp.add(row_img)

        row_pt = Adw.ActionRow(title="Copia de seguridad de tabla de particiones (sfdisk)")
        box3 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        box3.set_valign(Gtk.Align.CENTER)
        b_bpt = Gtk.Button(label="Guardar tabla…")
        b_bpt.connect("clicked", self._on_backup_pt)
        b_rpt = Gtk.Button(label="Restaurar tabla…")
        b_rpt.add_css_class("destructive-action")
        b_rpt.connect("clicked", self._on_restore_pt)
        box3.append(b_bpt)
        box3.append(b_rpt)
        row_pt.add_suffix(box3)
        grp.add(row_pt)
        root.append(grp)

        # Incremental Backup (rsync)
        inc_grp = Adw.PreferencesGroup(title="4. Copia incremental de archivos (rsync)")
        self.inc_src_row = Adw.EntryRow(title="Carpeta origen (ej: /media/...)")
        self.inc_dst_row = Adw.EntryRow(title="Carpeta destino backup")
        inc_btn = Gtk.Button(label="Sincronizar incremental")
        inc_btn.set_valign(Gtk.Align.CENTER)
        inc_btn.add_css_class("suggested-action")
        inc_btn.connect("clicked", self._on_incremental)
        self.inc_dst_row.add_suffix(inc_btn)
        inc_grp.add(self.inc_src_row)
        inc_grp.add(self.inc_dst_row)
        root.append(inc_grp)

        self.console = ConsoleProgressBox(title="Estado de clonado y copias")
        root.append(self.console)

    def _run_helper(self, args: list[str]) -> None:
        self.console.clear()
        self.console.append_line(f"$ androfus-helper {' '.join(args)}")

        def _worker() -> None:
            def _ev(ev: dict) -> None:
                if ev.get("type") == "progress":
                    self.console.set_progress(float(ev.get("percent", 0)), str(ev.get("message", "")), float(ev.get("speed_mb_s", 0)))

            code, res, err = run_privileged_helper(args, on_event=_ev)
            self.console.append_line(f"[OK] {res.get('data')}" if code == 0 and res else f"[ERROR] {err}")

        threading.Thread(target=_worker, daemon=True).start()

    def _on_u2u(self, *_args) -> None:
        dry = self.dry_row.get_active()
        s = self.src_usb.get_selected_device()
        d = self.dst_usb.get_selected_device()
        if (not s or not d) and not dry:
            self.console.append_line("[AVISO] Selecciona USB origen y USB destino.")
            return
        sp = s.path if s else "/dev/sdX_src"
        dp = d.path if d else "/dev/sdY_dst"
        args = ["clone-usb-to-usb", "--src", sp, "--dst", dp]
        if self.verify_row.get_active():
            args.append("--verify")
        if dry:
            args.append("--dry-run")
            self._run_helper(args)
            return
        confirm_destructive_action(self._get_window(), "¿Clonar USB completo?", f"{sp} -> {dp}. Se sobrescribirá {dp}.", "Clonar", lambda: self._run_helper(args))

    def _on_p2p(self, *_args) -> None:
        dry = self.dry_row.get_active()
        s = self.src_usb.get_selected_device()
        d = self.dst_usb.get_selected_device()
        sp = s.path if s else "/dev/sdX_src"
        dp = d.path if d else "/dev/sdY_dst"
        args = ["partition-copy", "--src-device", sp, "--src-num", "1", "--dst-device", dp, "--dst-num", "1"] + (["--dry-run"] if dry else [])
        self._run_helper(args)

    def _on_create_img(self, *_args) -> None:
        dry = self.dry_row.get_active()
        s = self.src_usb.get_selected_device()
        if not s and not dry:
            return
        dlg = Gtk.FileDialog(title="Guardar imagen completa .img", initial_name="usb_backup.img")
        dlg.save(self._get_window(), None, lambda d, r: self._save_helper(d, r, "clone-to-img", s.path if s else "/dev/sdX_sim", dry))

    def _save_helper(self, dlg: Gtk.FileDialog, res: Gio.AsyncResult, cmd: str, dev_path: str, dry: bool) -> None:
        try:
            gf = dlg.save_finish(res)
        except GLib.Error:
            return
        if not gf or not gf.get_path():
            return
        args = [cmd, "--device", dev_path, "--output", gf.get_path()] + (["--dry-run"] if dry else [])
        self._run_helper(args)

    def _on_rescue_clone(self, *_args) -> None:
        dry = self.dry_row.get_active()
        s = self.src_usb.get_selected_device()
        if not s and not dry:
            return
        dlg = Gtk.FileDialog(title="Guardar imagen rescatada (.img) + .map", initial_name="usb_rescued.img")
        dlg.save(self._get_window(), None, lambda d, r: self._do_rescue(d, r, s.path if s else "/dev/sdX_sim", dry))

    def _do_rescue(self, dlg: Gtk.FileDialog, res: Gio.AsyncResult, dev_path: str, dry: bool) -> None:
        try:
            gf = dlg.save_finish(res)
        except GLib.Error:
            return
        if not gf or not gf.get_path():
            return
        out = gf.get_path()
        args = ["clone-rescue", "--src", dev_path, "--dst", out, "--map", out + ".map"] + (["--dry-run"] if dry else [])
        self._run_helper(args)

    def _on_compress_img(self, *_args) -> None:
        dlg = Gtk.FileDialog(title="Seleccionar .img para comprimir con zstd")
        dlg.open(self._get_window(), None, self._do_compress)

    def _do_compress(self, dlg: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
        try:
            gf = dlg.open_finish(res)
        except GLib.Error:
            return
        if not gf or not gf.get_path():
            return
        src = gf.get_path()
        dst = src + ".zst"
        self.console.clear()

        def _worker() -> None:
            try:
                out = shrink_and_compress_image(src, dst, method="zstd", progress_cb=self.console.set_progress)
                self.console.append_line(f"[OK] {out}")
            except Exception as exc:  # noqa: BLE001
                self.console.append_line(f"[ERROR] {exc}")

        threading.Thread(target=_worker, daemon=True).start()

    def _on_backup_pt(self, *_args) -> None:
        dry = self.dry_row.get_active()
        s = self.src_usb.get_selected_device()
        if not s and not dry:
            return
        dlg = Gtk.FileDialog(title="Guardar volcado de tabla de particiones", initial_name="ptable.sfdisk")
        dlg.save(self._get_window(), None, lambda d, r: self._save_helper(d, r, "backup-ptable", s.path if s else "/dev/sdX_sim", dry))

    def _on_restore_pt(self, *_args) -> None:
        dry = self.dry_row.get_active()
        s = self.src_usb.get_selected_device()
        if not s and not dry:
            return
        dlg = Gtk.FileDialog(title="Elegir archivo .sfdisk a restaurar")
        dlg.open(self._get_window(), None, lambda d, r: self._open_restore_pt(d, r, s.path if s else "/dev/sdX_sim", dry))

    def _open_restore_pt(self, dlg: Gtk.FileDialog, res: Gio.AsyncResult, dev_path: str, dry: bool) -> None:
        try:
            gf = dlg.open_finish(res)
        except GLib.Error:
            return
        if not gf or not gf.get_path():
            return
        args = ["restore-ptable", "--device", dev_path, "--input", gf.get_path()] + (["--dry-run"] if dry else [])
        self._run_helper(args)

    def _on_incremental(self, *_args) -> None:
        src = self.inc_src_row.get_text().strip()
        dst = self.inc_dst_row.get_text().strip()
        if not src or not dst:
            self.console.append_line("[AVISO] Indica carpeta origen y destino.")
            return
        self.console.clear()

        def _worker() -> None:
            try:
                out = incremental_file_backup(src, dst, progress_cb=self.console.set_progress)
                self.console.append_line(f"[OK] {out}")
            except Exception as exc:  # noqa: BLE001
                self.console.append_line(f"[ERROR] {exc}")

        threading.Thread(target=_worker, daemon=True).start()
