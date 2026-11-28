"""Module 8: Recovery & Repair view (File Signature Carving, Lost Partitions, FS/GPT/MBR Repair & Reports)."""

from __future__ import annotations

import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from androfus.core.i18n import tr as _  # noqa: E402
from androfus.core.privileged import run_privileged_helper  # noqa: E402
from androfus.core.recovery_lab import (  # noqa: E402
    CarvedFile,
    carve_recoverable_files,
    export_recovery_report,
    scan_lost_partitions,
)
from androfus.ui.widgets import ConsoleProgressBox, UsbSelectorGroup, confirm_destructive_action  # noqa: E402


class RecoveryView(Gtk.ScrolledWindow):
    """Signature file carving, lost partition scan, FS/GPT/MBR repair & recovery reports."""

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

        self.usb_group = UsbSelectorGroup(title=_("1. USB Drive (or disk image below)"))
        root.append(self.usb_group)

        grp = Adw.PreferencesGroup(title=_("2. File & Partition Recovery (from .img or USB)"))
        self.img_row = Adw.ActionRow(title=_("Disk image .img (optional)"), subtitle=_("Analyze .img files or USB drives"))
        pick_img = Gtk.Button(label=_("Choose .img…"))
        pick_img.set_valign(Gtk.Align.CENTER)
        pick_img.connect("clicked", self._on_pick_img)
        self.img_row.add_suffix(pick_img)
        grp.add(self.img_row)

        carve_row = Adw.ActionRow(title=_("Signature carving (JPEG, PNG, PDF, ZIP, SQLite, ELF)"))
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        box.set_valign(Gtk.Align.CENTER)
        b_prev = Gtk.Button(label=_("Preview Files"))
        b_prev.add_css_class("suggested-action")
        b_prev.connect("clicked", self._on_preview_carve)
        b_ext = Gtk.Button(label=_("Extract to Folder…"))
        b_ext.connect("clicked", self._on_extract_carve)
        b_part = Gtk.Button(label=_("Lost Partitions"))
        b_part.connect("clicked", self._on_scan_parts)
        b_rep = Gtk.Button(label=_("Export Report…"))
        b_rep.connect("clicked", self._on_export_report)
        for b in (b_prev, b_ext, b_part, b_rep):
            box.append(b)
        carve_row.add_suffix(box)
        grp.add(carve_row)
        root.append(grp)

        rep_grp = Adw.PreferencesGroup(title=_("3. Filesystem & Partition Table Repair (via Polkit)"))
        self.dry_row = Adw.SwitchRow(title=_("Simulation mode (--dry-run)"), active=False)
        rep_grp.add(self.dry_row)

        rep_row = Adw.ActionRow(title=_("Emergency repair"))
        rbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        rbox.set_valign(Gtk.Align.CENTER)
        for lbl, cmd in [
            (_("Repair FS #1"), "repair-fs"),
            (_("Repair GPT (sgdisk -e)"), "repair-gpt"),
            (_("Repair MBR 0x55AA Boot Sign"), "repair-mbr"),
        ]:
            b = Gtk.Button(label=lbl)
            b.connect("clicked", lambda _b, c=cmd: self._on_repair(c))
            rbox.append(b)
        rep_row.add_suffix(rbox)
        rep_grp.add(rep_row)
        root.append(rep_grp)

        self.console = ConsoleProgressBox(title=_("Recovery & Repair Results"))
        root.append(self.console)

    def _on_pick_img(self, *_args) -> None:
        dlg = Gtk.FileDialog(title=_("Select .img File for Recovery"))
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
            self.console.append_line(_("[WARN] Choose a .img file first (created via 1:1 cloning)."))
            return
        src = self._image_path
        self.console.clear()

        def _worker() -> None:
            found = carve_recoverable_files(src, max_mb=64)
            self._last_carved = found
            self.console.append_line(_("Recoverable files found: {count}", count=len(found)))
            for f in found[:60]:
                self.console.append_line(f"  #{f.index:03d} [{f.kind}] {f.size_bytes} B @ 0x{f.offset:X}  hex={f.preview_hex[:16]}")
            self.console.set_progress(100.0, _("{count} files found", count=len(found)), 0.0)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_extract_carve(self, *_args) -> None:
        if not self._image_path:
            self.console.append_line(_("[WARN] Choose a .img file first."))
            return
        dlg = Gtk.FileDialog(title=_("Choose Output Folder for Recovered Files"))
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
            self.console.set_progress(100.0, _("Extracted {count} files to {out_dir}", count=len(found), out_dir=out_dir), 0.0)
            self.console.append_line(_("[OK] Saved {count} files in {out_dir}", count=len(found), out_dir=out_dir))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_scan_parts(self, *_args) -> None:
        if not self._image_path:
            self.console.append_line(_("[WARN] Choose a .img file first."))
            return
        parts = scan_lost_partitions(self._image_path, max_mb=64)
        self._last_parts = parts
        self.console.clear()
        self.console.append_line(_("Partition signatures found: {count}", count=len(parts)))
        for p in parts:
            self.console.append_line(f"  LBA {p['lba']} (0x{p['offset']:X}): {p['type']}")

    def _on_export_report(self, *_args) -> None:
        dlg = Gtk.FileDialog(title=_("Save Recovery Report"), initial_name="recovery_report.json")
        dlg.save(self._get_window(), None, self._do_save_rep)

    def _do_save_rep(self, dlg: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
        try:
            gf = dlg.save_finish(res)
        except GLib.Error:
            return
        if gf and gf.get_path():
            path = export_recovery_report(self._last_carved, self._last_parts, gf.get_path())
            self.console.append_line(_("[OK] Report exported to {path}", path=path))

    def _on_repair(self, cmd: str) -> None:
        dry = self.dry_row.get_active()
        dev = self.usb_group.get_selected_device()
        if not dev and not dry:
            self.console.append_line(_("[WARN] Connect a USB drive."))
            return
        path = dev.path if dev else "/dev/sdX_sim"
        args = [cmd, "--device", path] + (["--dry-run"] if dry else [])
        if dry:
            self._run_helper(args)
            return
        confirm_destructive_action(
            self._get_window(),
            _("Confirm Repair"),
            _("Run '{cmd}' on {path}?", cmd=cmd, path=path),
            _("Repair"),
            lambda: self._run_helper(args),
        )

    def _run_helper(self, args: list[str]) -> None:
        self.console.clear()

        def _worker() -> None:
            code, res, err = run_privileged_helper(args)
            self.console.append_line(f"[OK] {res.get('data')}" if code == 0 and res else _("[ERROR] {err}", err=err))

        threading.Thread(target=_worker, daemon=True).start()
