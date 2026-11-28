"""Module 12: Hex Sector Viewer, Binary Image Comparator, Hashes, Shrinker, Analyzer, Duplicates & Rename."""

from __future__ import annotations

import os
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from androfus.core.disks import format_bytes  # noqa: E402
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
    """Herramientas avanzadas de almacenamiento: Hex/LBA, Comparador Binario, Hashes, Compresión y Limpieza."""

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

        # ---- 1. Visor Hexadecimal LBA & Metadatos ----
        self.usb_group = UsbSelectorGroup(title="Unidad USB (para lectura de sectores LBA con privilegios)")
        root.append(self.usb_group)

        hgrp = Adw.PreferencesGroup(
            title="1. Visor Hexadecimal de Discos & Inspector de Sectores LBA",
            description="Inspecciona LBA 0 (MBR), LBA 1 (GPT), tablas de particiones, superbloques y metadatos.",
        )
        self.hex_file_row = Adw.ActionRow(title="O archivo ISO/IMG local", subtitle="Si no seleccionas archivo se leerá el USB")
        hf_btn = Gtk.Button(label="Archivo…")
        hf_btn.set_valign(Gtk.Align.CENTER)
        hf_btn.connect("clicked", lambda *_: self._pick_file(lambda p: (setattr(self, "_hex_file", p), self.hex_file_row.set_subtitle(p))))
        self.hex_file_row.add_suffix(hf_btn)
        hgrp.add(self.hex_file_row)

        self.lba_spin = Adw.SpinRow.new_with_range(0, 10000000, 1)
        self.lba_spin.set_title("Sector inicial (LBA)")
        hgrp.add(self.lba_spin)

        self.cnt_spin = Adw.SpinRow.new_with_range(1, 16, 1)
        self.cnt_spin.set_title("Cantidad de sectores (512 B)")
        self.cnt_spin.set_value(1)
        hgrp.add(self.cnt_spin)

        h_act = Adw.ActionRow(title="Leer sector y analizar firmas")
        hb = Gtk.Button(label="Inspeccionar Hex / LBA")
        hb.set_valign(Gtk.Align.CENTER)
        hb.add_css_class("suggested-action")
        hb.connect("clicked", self._on_read_hex)
        h_act.add_suffix(hb)
        hgrp.add(h_act)
        root.append(hgrp)

        # ---- 2. Comparador Binario & Generador de Hashes ----
        cgrp = Adw.PreferencesGroup(title="2. Comparador Binario de Imágenes y Generador de Hashes (MD5/SHA-256/SHA-512)")
        cmp_row = Adw.ActionRow(title="Comparar dos archivos (.img/.iso/.bin) byte a byte", subtitle="Elige A y B")
        c_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        c_box.set_valign(Gtk.Align.CENTER)
        b_ca = Gtk.Button(label="Archivo A…")
        b_ca.connect("clicked", lambda *_: self._pick_file(lambda p: setattr(self, "_cmp_a", p)))
        b_cb = Gtk.Button(label="Archivo B…")
        b_cb.connect("clicked", lambda *_: self._pick_file(lambda p: setattr(self, "_cmp_b", p)))
        b_cmp = Gtk.Button(label="Comparar")
        b_cmp.add_css_class("suggested-action")
        b_cmp.connect("clicked", self._on_compare)
        for b in (b_ca, b_cb, b_cmp):
            c_box.append(b)
        cmp_row.add_suffix(c_box)
        cgrp.add(cmp_row)

        self.hash_row = Adw.ActionRow(title="Calcular hashes MD5 + SHA-256 + SHA-512", subtitle="Ningún archivo elegido")
        h_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        h_box.set_valign(Gtk.Align.CENTER)
        b_hf = Gtk.Button(label="Archivo…")
        b_hf.connect("clicked", lambda *_: self._pick_file(lambda p: (setattr(self, "_hash_file", p), self.hash_row.set_subtitle(p))))
        b_hc = Gtk.Button(label="Generar Hashes")
        b_hc.connect("clicked", self._on_hash)
        h_box.append(b_hf)
        h_box.append(b_hc)
        self.hash_row.add_suffix(h_box)
        cgrp.add(self.hash_row)

        self.shrink_row = Adw.ActionRow(title="Comprimir / Recortar imagen (.zst / .xz / .gz / trim)", subtitle="Elige una imagen origen")
        s_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        s_box.set_valign(Gtk.Align.CENTER)
        b_sf = Gtk.Button(label="Imagen…")
        b_sf.connect("clicked", lambda *_: self._pick_file(lambda p: (setattr(self, "_shrink_src", p), self.shrink_row.set_subtitle(p))))
        self.shrink_combo = Gtk.DropDown.new_from_strings(["zstd", "xz", "gzip", "trim"])
        b_sg = Gtk.Button(label="Exportar…")
        b_sg.connect("clicked", self._on_shrink)
        for w in (b_sf, self.shrink_combo, b_sg):
            s_box.append(w)
        self.shrink_row.add_suffix(s_box)
        cgrp.add(self.shrink_row)
        root.append(cgrp)

        # ---- 3. Analizador, Duplicados, Basura y Renombrador ----
        fgrp = Adw.PreferencesGroup(title="3. Analizador, Duplicados SHA-256, Basura USB y Renombrado por Lotes")
        self.folder_row = Adw.ActionRow(title="Carpeta o USB montado a analizar", subtitle="Ninguna carpeta")
        f_btn = Gtk.Button(label="Carpeta…")
        f_btn.set_valign(Gtk.Align.CENTER)
        f_btn.connect("clicked", self._on_pick_folder)
        self.folder_row.add_suffix(f_btn)
        fgrp.add(self.folder_row)

        f_act = Adw.ActionRow(title="Operaciones sobre la carpeta")
        fb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        fb.set_valign(Gtk.Align.CENTER)
        b_an = Gtk.Button(label="Analizar espacio")
        b_an.connect("clicked", self._on_analyze)
        b_dp = Gtk.Button(label="Duplicados")
        b_dp.connect("clicked", self._on_dups)
        b_dd = Gtk.Button(label="Borrar duplicados")
        b_dd.add_css_class("destructive-action")
        b_dd.connect("clicked", self._on_delete_dups)
        b_jk = Gtk.Button(label="Buscar basura")
        b_jk.connect("clicked", self._on_junk_scan)
        b_jc = Gtk.Button(label="Limpiar basura")
        b_jc.add_css_class("destructive-action")
        b_jc.connect("clicked", self._on_junk_clean)
        for b in (b_an, b_dp, b_dd, b_jk, b_jc):
            fb.append(b)
        f_act.add_suffix(fb)
        fgrp.add(f_act)

        self.ren_prefix = Adw.EntryRow(title="Renombrar prefijo")
        self.ren_suffix = Adw.EntryRow(title="Renombrar sufijo")
        self.ren_find = Adw.EntryRow(title="Buscar texto")
        self.ren_replace = Adw.EntryRow(title="Reemplazar por")
        for r in (self.ren_prefix, self.ren_suffix, self.ren_find, self.ren_replace):
            fgrp.add(r)

        r_act = Adw.ActionRow(title="Renombrado seguro por lotes")
        rb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        rb.set_valign(Gtk.Align.CENTER)
        b_rp = Gtk.Button(label="Previsualizar")
        b_rp.connect("clicked", self._on_rename_preview)
        b_ra = Gtk.Button(label="Aplicar cambios")
        b_ra.add_css_class("suggested-action")
        b_ra.connect("clicked", self._on_rename_apply)
        rb.append(b_rp)
        rb.append(b_ra)
        r_act.add_suffix(rb)
        fgrp.add(r_act)
        root.append(fgrp)

        self.console = ConsoleProgressBox(title="Visor Hex / Comparador / Hashes / Análisis")
        root.append(self.console)

    def _pick_file(self, setter) -> None:
        dlg = Gtk.FileDialog(title="Seleccionar archivo")
        dlg.open(self._get_window(), None, lambda d, r: self._finish_file(d, r, setter))

    def _finish_file(self, dlg: Gtk.FileDialog, res: Gio.AsyncResult, setter) -> None:
        try:
            gf = dlg.open_finish(res)
        except GLib.Error:
            return
        if gf and gf.get_path():
            setter(gf.get_path())

    def _on_pick_folder(self, *_args) -> None:
        dlg = Gtk.FileDialog(title="Seleccionar carpeta")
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
            self.console.append_line(f"Origen: {res.source} | LBA {res.lba} | Firmas: {', '.join(res.signatures)}")
            self.console.append_line(res.hex_dump)
            return
        dev = self.usb_group.get_selected_device()
        if not dev:
            self.console.append_line("[AVISO] Elige un archivo local o conecta un USB.")
            return

        def _worker() -> None:
            code, result, err = run_privileged_helper(["read-sector", "--device", dev.path, "--lba", str(lba), "--count", str(cnt)])
            if code == 0 and result:
                sigs = ", ".join(result.get("signatures") or [])
                self.console.append_line(f"USB: {dev.path} | LBA {lba} | Firmas: {sigs}")
                self.console.append_line(str(result.get("hex_dump", "")))
            else:
                self.console.append_line(f"[ERROR] {err or result}")

        threading.Thread(target=_worker, daemon=True).start()

    def _on_compare(self, *_args) -> None:
        if not self._cmp_a or not self._cmp_b:
            self.console.append_line("[AVISO] Selecciona Archivo A y Archivo B.")
            return
        self.console.clear()
        self.console.set_progress(25.0, "Comparando byte a byte…")

        def _worker() -> None:
            res = compare_binary_images(self._cmp_a, self._cmp_b)
            self.console.set_progress(100.0, "Comparación completada")
            self.console.append_line(f"Idénticos: {'SÍ' if res['identical'] else 'NO'} | A={format_bytes(int(res['size_a']))} | B={format_bytes(int(res['size_b']))}")
            for off, ba, bb in res["first_diffs"]:  # type: ignore[attr-defined]
                self.console.append_line(f"  Offset 0x{off:08X}: A=0x{ba:02X} != B=0x{bb:02X}")

        threading.Thread(target=_worker, daemon=True).start()

    def _on_hash(self, *_args) -> None:
        if not self._hash_file:
            return
        path = self._hash_file
        self.console.clear()
        self.console.set_progress(20.0, "Calculando MD5 / SHA-256 / SHA-512…")

        def _worker() -> None:
            md5 = compute_checksum(path, "md5")
            sha256 = compute_checksum(path, "sha256")
            sha512 = compute_checksum(path, "sha512")
            self.console.set_progress(100.0, "Hashes listos")
            self.console.append_line(f"Archivo : {path}\nMD5     : {md5}\nSHA-256 : {sha256}\nSHA-512 : {sha512}")

        threading.Thread(target=_worker, daemon=True).start()

    def _on_shrink(self, *_args) -> None:
        if not self._shrink_src:
            return
        method = ["zstd", "xz", "gzip", "trim"][self.shrink_combo.get_selected()]
        ext = {"zstd": ".zst", "xz": ".xz", "gzip": ".gz", "trim": ".trimmed.img"}[method]
        dlg = Gtk.FileDialog(title="Guardar imagen procesada", initial_name=os.path.basename(self._shrink_src) + ext)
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
        self.console.append_line(f"Total: {format_bytes(rep.total_bytes)} | {rep.file_count} archivos | {rep.dir_count} carpetas")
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
        self.console.append_line(f"Grupos duplicados: {len(groups)} | Recuperable: {format_bytes(reclaim)}")
        for g in groups[:20]:
            self.console.append_line(f"  SHA256 {g.sha256[:12]}… ({format_bytes(g.size_bytes)}) x{len(g.paths)} -> conserva {g.paths[0]}")

    def _on_delete_dups(self, *_args) -> None:
        if not self._dup_delete_paths:
            return
        confirm_destructive_action(
            self._get_window(),
            f"¿Eliminar {len(self._dup_delete_paths)} copias duplicadas?",
            "Se conservará siempre el primer archivo de cada grupo.",
            "Sí, eliminar",
            lambda: self.console.append_line(f"Eliminados: {delete_files(self._dup_delete_paths)[0]}"),
        )

    def _on_junk_scan(self, *_args) -> None:
        if not self._folder:
            return
        self.console.clear()
        items = scan_usb_junk(self._folder)
        self._junk_paths = [p for p, _ in items]
        self.console.append_line(f"Archivos basura encontrados: {len(items)}")
        for p, s in items[:40]:
            self.console.append_line(f"  • {p} ({format_bytes(s)})")

    def _on_junk_clean(self, *_args) -> None:
        if not self._junk_paths:
            return
        cnt, errs = clean_usb_junk(self._junk_paths)
        self._junk_paths = []
        self.console.append_line(f"[OK] Eliminados {cnt} elementos basura. Errores: {len(errs)}")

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
        self.console.append_line(f"Cambios propuestos: {len(self._rename_plan)}")
        for op in self._rename_plan[:40]:
            self.console.append_line(f"  {os.path.basename(op.src)} -> {os.path.basename(op.dst)}")

    def _on_rename_apply(self, *_args) -> None:
        if not self._rename_plan:
            return
        cnt, errs = apply_batch_rename(self._rename_plan)
        self._rename_plan = []
        self.console.append_line(f"[OK] Renombrados {cnt} archivos. Errores: {errs}")
