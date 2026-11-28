"""Module 12: Hex Sector Viewer, Binary Image Comparator, Hashes, Shrinker, Analyzer, Duplicates & Rename."""

from __future__ import annotations

import os
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from androfus.core.disks import format_bytes  # noqa: E402
from androfus.core.i18n import tr as _  # noqa: E402
from androfus.core.image_tools import shrink_and_compress_image  # noqa: E402
from androfus.core.iso import compute_checksum  # noqa: E402
from androfus.core.privileged import run_privileged_helper  # noqa: E402
from androfus.core.sector_lab import compare_binary_images, read_file_or_device_sectors  # noqa: E402
from androfus.core.storage_tools import (  # noqa: E402
    RenameOp,
    analyze_storage,
    apply_batch_rename,
    clean_usb_junk,
    delete_files,
    find_duplicates,
    preview_batch_rename,
    scan_usb_junk,
)
from androfus.ui.widgets import ConsoleProgressBox, UsbSelectorGroup, confirm_destructive_action  # noqa: E402


class AdvancedStorageView(Gtk.ScrolledWindow):
    """Advanced storage engineering: Hex/LBA, Binary Comparator, Hashes, Shrinker, Analyzer & Cleanup."""

    def __init__(self, get_window) -> None:
        super().__init__(vexpand=True, hexpand=True)
        self._get_window = get_window
        self._hex_file: str | None = None
        self._cmp_a: str | None = None
        self._cmp_b: str | None = None
        self._hash_file: str | None = None
        self._shrink_src: str | None = None
        self._folder: str | None = None
        self._dup_delete_paths: list[str] = []
        self._junk_paths: list[str] = []
        self._rename_plan: list[RenameOp] = []

        clamp = Adw.Clamp(maximum_size=900, margin_top=18, margin_bottom=24, margin_start=16, margin_end=16)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        clamp.set_child(root)
        self.set_child(clamp)

        self.usb_group = UsbSelectorGroup(title=_("USB Drive (for privileged LBA sector inspection)"))
        root.append(self.usb_group)

        hgrp = Adw.PreferencesGroup(
            title=_("1. Disk Hex Viewer & LBA Sector / Metadata Inspector"),
            description=_("Inspect LBA 0 (MBR), LBA 1 (GPT), partition tables, superblocks, and raw metadata."),
        )
        self.hex_file_row = Adw.ActionRow(
            title=_("Or local ISO/IMG file"),
            subtitle=_("If no file is chosen, the selected USB drive will be read"),
        )
        hf_btn = Gtk.Button(label=_("File…"))
        hf_btn.set_valign(Gtk.Align.CENTER)
        hf_btn.connect("clicked", lambda *_: self._pick_file(lambda p: (setattr(self, "_hex_file", p), self.hex_file_row.set_subtitle(p))))
        self.hex_file_row.add_suffix(hf_btn)
        hgrp.add(self.hex_file_row)

        self.lba_spin = Adw.SpinRow.new_with_range(0, 10000000, 1)
        self.lba_spin.set_title(_("Starting sector (LBA)"))
        hgrp.add(self.lba_spin)

        self.cnt_spin = Adw.SpinRow.new_with_range(1, 16, 1)
        self.cnt_spin.set_title(_("Sector count (512 B)"))
        self.cnt_spin.set_value(1)
        hgrp.add(self.cnt_spin)

        h_act = Adw.ActionRow(title=_("Read sectors and decode signatures"))
        hb = Gtk.Button(label=_("Inspect Hex / LBA"))
        hb.set_valign(Gtk.Align.CENTER)
        hb.add_css_class("suggested-action")
        hb.connect("clicked", self._on_read_hex)
        h_act.add_suffix(hb)
        hgrp.add(h_act)
        root.append(hgrp)

        cgrp = Adw.PreferencesGroup(title=_("2. Binary Image Comparator & Hash Generator (MD5 / SHA-256 / SHA-512)"))
        cmp_row = Adw.ActionRow(title=_("Compare two files (.img/.iso/.bin) byte-by-byte"), subtitle=_("Select File A and File B"))
        c_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        c_box.set_valign(Gtk.Align.CENTER)
        b_ca = Gtk.Button(label=_("File A…"))
        b_ca.connect("clicked", lambda *_: self._pick_file(lambda p: setattr(self, "_cmp_a", p)))
        b_cb = Gtk.Button(label=_("File B…"))
        b_cb.connect("clicked", lambda *_: self._pick_file(lambda p: setattr(self, "_cmp_b", p)))
        b_cmp = Gtk.Button(label=_("Compare"))
        b_cmp.add_css_class("suggested-action")
        b_cmp.connect("clicked", self._on_compare)
        for b in (b_ca, b_cb, b_cmp):
            c_box.append(b)
        cmp_row.add_suffix(c_box)
        cgrp.add(cmp_row)

        self.hash_row = Adw.ActionRow(title=_("Compute MD5 + SHA-256 + SHA-512 checksums"), subtitle=_("No file chosen"))
        h_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        h_box.set_valign(Gtk.Align.CENTER)
        b_hf = Gtk.Button(label=_("File…"))
        b_hf.connect("clicked", lambda *_: self._pick_file(lambda p: (setattr(self, "_hash_file", p), self.hash_row.set_subtitle(p))))
        b_hc = Gtk.Button(label=_("Generate Hashes"))
        b_hc.connect("clicked", self._on_hash)
        h_box.append(b_hf)
        h_box.append(b_hc)
        self.hash_row.add_suffix(h_box)
        cgrp.add(self.hash_row)

        self.shrink_row = Adw.ActionRow(title=_("Compress / Trim image (.zst / .xz / .gz / trim)"), subtitle=_("Choose source image"))
        s_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        s_box.set_valign(Gtk.Align.CENTER)
        b_sf = Gtk.Button(label=_("Image…"))
        b_sf.connect("clicked", lambda *_: self._pick_file(lambda p: (setattr(self, "_shrink_src", p), self.shrink_row.set_subtitle(p))))
        self.shrink_combo = Gtk.DropDown.new_from_strings(["zstd", "xz", "gzip", "trim"])
        b_sg = Gtk.Button(label=_("Export…"))
        b_sg.connect("clicked", self._on_shrink)
        for w in (b_sf, self.shrink_combo, b_sg):
            s_box.append(w)
        self.shrink_row.add_suffix(s_box)
        cgrp.add(self.shrink_row)
        root.append(cgrp)

        fgrp = Adw.PreferencesGroup(title=_("3. Analyzer, SHA-256 Duplicates, USB Junk Cleaner & Batch Rename"))
        self.folder_row = Adw.ActionRow(title=_("Folder or mounted USB to analyze"), subtitle=_("No folder selected"))
        f_btn = Gtk.Button(label=_("Folder…"))
        f_btn.set_valign(Gtk.Align.CENTER)
        f_btn.connect("clicked", self._on_pick_folder)
        self.folder_row.add_suffix(f_btn)
        fgrp.add(self.folder_row)

        f_act = Adw.ActionRow(title=_("Folder cleanup operations"))
        fb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        fb.set_valign(Gtk.Align.CENTER)
        b_an = Gtk.Button(label=_("Analyze Space"))
        b_an.connect("clicked", self._on_analyze)
        b_dp = Gtk.Button(label=_("Duplicates"))
        b_dp.connect("clicked", self._on_dups)
        b_dd = Gtk.Button(label=_("Delete Duplicates"))
        b_dd.add_css_class("destructive-action")
        b_dd.connect("clicked", self._on_delete_dups)
        b_jk = Gtk.Button(label=_("Scan Junk"))
        b_jk.connect("clicked", self._on_junk_scan)
        b_jc = Gtk.Button(label=_("Clean Junk"))
        b_jc.add_css_class("destructive-action")
        b_jc.connect("clicked", self._on_junk_clean)
        for b in (b_an, b_dp, b_dd, b_jk, b_jc):
            fb.append(b)
        f_act.add_suffix(fb)
        fgrp.add(f_act)

        self.ren_prefix = Adw.EntryRow(title=_("Rename prefix"))
        self.ren_suffix = Adw.EntryRow(title=_("Rename suffix"))
        self.ren_find = Adw.EntryRow(title=_("Find text"))
        self.ren_replace = Adw.EntryRow(title=_("Replace with"))
        for r in (self.ren_prefix, self.ren_suffix, self.ren_find, self.ren_replace):
            fgrp.add(r)

        r_act = Adw.ActionRow(title=_("Safe batch rename"))
        rb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        rb.set_valign(Gtk.Align.CENTER)
        b_rp = Gtk.Button(label=_("Preview"))
        b_rp.connect("clicked", self._on_rename_preview)
        b_ra = Gtk.Button(label=_("Apply Changes"))
        b_ra.add_css_class("suggested-action")
        b_ra.connect("clicked", self._on_rename_apply)
        rb.append(b_rp)
        rb.append(b_ra)
        r_act.add_suffix(rb)
        fgrp.add(r_act)
        root.append(fgrp)

        self.console = ConsoleProgressBox(title=_("Hex / Comparator / Hashes / Analysis"))
        root.append(self.console)

    def _pick_file(self, setter) -> None:
        dlg = Gtk.FileDialog(title=_("Select File"))
        dlg.open(self._get_window(), None, lambda d, r: self._finish_file(d, r, setter))

    def _finish_file(self, dlg: Gtk.FileDialog, res: Gio.AsyncResult, setter) -> None:
        try:
            gf = dlg.open_finish(res)
        except GLib.Error:
            return
        if gf and gf.get_path():
            setter(gf.get_path())

    def _on_pick_folder(self, *_args) -> None:
        dlg = Gtk.FileDialog(title=_("Select Folder"))
        dlg.select_folder(self._get_window(), None, self._finish_folder)

    def _finish_folder(self, dlg: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
        try:
            gf = dlg.select_folder_finish(res)
        except GLib.Error:
            return
        if gf and gf.get_path():
            self._folder = gf.get_path()
            self.folder_row.set_subtitle(self._folder)

    def _on_read_hex(self, *_args) -> None:
        lba = int(self.lba_spin.get_value())
        cnt = int(self.cnt_spin.get_value())
        self.console.clear()
        if self._hex_file:
            res = read_file_or_device_sectors(self._hex_file, lba=lba, count=cnt)
            self.console.append_line(_("Source: {src} | LBA {lba} | Signatures: {sigs}", src=res.source, lba=res.lba, sigs=", ".join(res.signatures)))
            self.console.append_line(res.hex_dump)
            return
        dev = self.usb_group.get_selected_device()
        if not dev:
            self.console.append_line(_("[WARN] Choose a local file or connect a USB drive."))
            return

        def _worker() -> None:
            code, result, err = run_privileged_helper(["read-sector", "--device", dev.path, "--lba", str(lba), "--count", str(cnt)])
            if code == 0 and result:
                sigs = ", ".join(result.get("signatures") or [])
                self.console.append_line(_("USB: {path} | LBA {lba} | Signatures: {sigs}", path=dev.path, lba=lba, sigs=sigs))
                self.console.append_line(str(result.get("hex_dump", "")))
            else:
                self.console.append_line(_("[ERROR] {err}", err=err or result))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_compare(self, *_args) -> None:
        if not self._cmp_a or not self._cmp_b:
            self.console.append_line(_("[WARN] Select File A and File B."))
            return
        self.console.clear()
        self.console.set_progress(25.0, _("Comparing byte-by-byte…"))

        def _worker() -> None:
            res = compare_binary_images(self._cmp_a, self._cmp_b)
            self.console.set_progress(100.0, _("Comparison complete"))
            id_txt = _("YES") if res["identical"] else _("NO")
            self.console.append_line(_("Identical: {id} | A={sa} | B={sb}", id=id_txt, sa=format_bytes(int(res["size_a"])), sb=format_bytes(int(res["size_b"]))))
            for off, ba, bb in res["first_diffs"]:  # type: ignore[attr-defined]
                self.console.append_line(f"  Offset 0x{off:08X}: A=0x{ba:02X} != B=0x{bb:02X}")

        threading.Thread(target=_worker, daemon=True).start()

    def _on_hash(self, *_args) -> None:
        if not self._hash_file:
            return
        path = self._hash_file
        self.console.clear()
        self.console.set_progress(20.0, _("Computing MD5 / SHA-256 / SHA-512…"))

        def _worker() -> None:
            md5 = compute_checksum(path, "md5")
            sha256 = compute_checksum(path, "sha256")
            sha512 = compute_checksum(path, "sha512")
            self.console.set_progress(100.0, _("Hashes ready"))
            self.console.append_line(f"File    : {path}\nMD5     : {md5}\nSHA-256 : {sha256}\nSHA-512 : {sha512}")

        threading.Thread(target=_worker, daemon=True).start()

    def _on_shrink(self, *_args) -> None:
        if not self._shrink_src:
            return
        method = ["zstd", "xz", "gzip", "trim"][self.shrink_combo.get_selected()]
        ext = {"zstd": ".zst", "xz": ".xz", "gzip": ".gz", "trim": ".trimmed.img"}[method]
        dlg = Gtk.FileDialog(title=_("Save Processed Image"), initial_name=os.path.basename(self._shrink_src) + ext)
        dlg.save(self._get_window(), None, lambda d, r: self._finish_shrink(d, r, method))

    def _finish_shrink(self, dlg: Gtk.FileDialog, res: Gio.AsyncResult, method: str) -> None:
        try:
            gf = dlg.save_finish(res)
        except GLib.Error:
            return
        if not gf or not gf.get_path():
            return
        dst = gf.get_path()
        src = self._shrink_src or ""
        self.console.clear()

        def _worker() -> None:
            info = shrink_and_compress_image(src, dst, method=method, progress_cb=self.console.set_progress)
            self.console.append_line(f"[OK] {info['method'].upper()} -> {info['output']} ({info['ratio_pct']}%)")

        threading.Thread(target=_worker, daemon=True).start()

    def _on_analyze(self, *_args) -> None:
        if not self._folder:
            return
        self.console.clear()
        rep = analyze_storage(self._folder)
        self.console.append_line(_("Total: {size} | {files} files | {dirs} folders", size=format_bytes(rep.total_bytes), files=rep.file_count, dirs=rep.dir_count))
        for cat, b in rep.categories.items():
            self.console.append_line(f"  {cat}: {format_bytes(b)}")
        for path, b in rep.largest_files[:10]:
            self.console.append_line(f"  Top: {format_bytes(b)} -> {path}")

    def _on_dups(self, *_args) -> None:
        if not self._folder:
            return
        self.console.clear()
        groups, reclaim = find_duplicates(self._folder)
        self._dup_delete_paths = [p for g in groups for p in g.paths[1:]]
        self.console.append_line(_("Duplicate groups: {groups} | Reclaimable: {size}", groups=len(groups), size=format_bytes(reclaim)))
        for g in groups[:20]:
            self.console.append_line(_("  SHA256 {h}… ({size}) x{cnt} -> keeps {keep}", h=g.sha256[:12], size=format_bytes(g.size_bytes), cnt=len(g.paths), keep=g.paths[0]))

    def _on_delete_dups(self, *_args) -> None:
        if not self._dup_delete_paths:
            return
        confirm_destructive_action(
            self._get_window(),
            _("Delete {count} duplicate copies?", count=len(self._dup_delete_paths)),
            _("The first file in each duplicate group is always kept."),
            _("Yes, Delete"),
            lambda: self.console.append_line(_("Deleted: {count}", count=delete_files(self._dup_delete_paths)[0])),
        )

    def _on_junk_scan(self, *_args) -> None:
        if not self._folder:
            return
        self.console.clear()
        items = scan_usb_junk(self._folder)
        self._junk_paths = [p for p, _ in items]
        self.console.append_line(_("Junk items found: {count}", count=len(items)))
        for p, s in items[:40]:
            self.console.append_line(f"  • {p} ({format_bytes(s)})")

    def _on_junk_clean(self, *_args) -> None:
        if not self._junk_paths:
            return
        cnt, errs = clean_usb_junk(self._junk_paths)
        self._junk_paths = []
        self.console.append_line(_("[OK] Deleted {cnt} junk item(s). Errors: {errs}", cnt=cnt, errs=len(errs)))

    def _on_rename_preview(self, *_args) -> None:
        if not self._folder:
            return
        self.console.clear()
        self._rename_plan = preview_batch_rename(
            self._folder,
            prefix=self.ren_prefix.get_text(),
            suffix=self.ren_suffix.get_text(),
            find_text=self.ren_find.get_text(),
            replace_text=self.ren_replace.get_text(),
        )
        self.console.append_line(_("Proposed renames: {count}", count=len(self._rename_plan)))
        for op in self._rename_plan[:40]:
            self.console.append_line(f"  {os.path.basename(op.src)} -> {os.path.basename(op.dst)}")

    def _on_rename_apply(self, *_args) -> None:
        if not self._rename_plan:
            return
        cnt, errs = apply_batch_rename(self._rename_plan)
        self._rename_plan = []
        self.console.append_line(_("[OK] Renamed {cnt} files. Errors: {errs}", cnt=cnt, errs=errs))
