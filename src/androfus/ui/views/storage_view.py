"""Storage Utility views: Storage Analyzer, Duplicate Finder, USB Junk Cleaner & Batch Renamer."""

from __future__ import annotations

import os
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from androfus.core.disks import format_bytes  # noqa: E402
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
from androfus.ui.widgets import ConsoleProgressBox, confirm_destructive_action  # noqa: E402


class _FolderPickerBase(Gtk.ScrolledWindow):
    def __init__(self, get_window, title: str, subtitle: str) -> None:
        super().__init__(vexpand=True, hexpand=True)
        self._get_window = get_window
        self._folder: str | None = None

        clamp = Adw.Clamp(maximum_size=840, margin_top=18, margin_bottom=24, margin_start=16, margin_end=16)
        self.root_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        clamp.set_child(self.root_box)
        self.set_child(clamp)

        grp = Adw.PreferencesGroup(title=title, description=subtitle)
        self.dir_row = Adw.ActionRow(title="Carpeta o USB montado", subtitle="Ninguna seleccionada")
        pick_btn = Gtk.Button(label="Elegir carpeta…")
        pick_btn.set_valign(Gtk.Align.CENTER)
        pick_btn.add_css_class("suggested-action")
        pick_btn.connect("clicked", self._on_pick)
        self.dir_row.add_suffix(pick_btn)
        grp.add(self.dir_row)
        self.top_group = grp
        self.root_box.append(grp)

    def _on_pick(self, *_args) -> None:
        dlg = Gtk.FileDialog(title="Seleccionar carpeta")
        dlg.select_folder(self._get_window(), None, self._finish_pick)

    def _finish_pick(self, dlg: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
        try:
            gf = dlg.select_folder_finish(res)
        except GLib.Error:
            return
        if gf and gf.get_path():
            self._folder = gf.get_path()
            self.dir_row.set_subtitle(self._folder)


class StorageAnalyzerView(_FolderPickerBase):
    def __init__(self, get_window) -> None:
        super().__init__(get_window, "Analizador de Almacenamiento", "Desglose por categorías, subcarpetas y archivos más grandes.")
        act = Adw.ActionRow(title="Escanear uso de espacio")
        btn = Gtk.Button(label="Analizar ahora")
        btn.set_valign(Gtk.Align.CENTER)
        btn.add_css_class("suggested-action")
        btn.connect("clicked", self._on_analyze)
        act.add_suffix(btn)
        self.top_group.add(act)

        self.console = ConsoleProgressBox(title="Informe de espacio")
        self.root_box.append(self.console)

    def _on_analyze(self, *_args) -> None:
        if not self._folder:
            self.console.append_line("[AVISO] Elige primero una carpeta.")
            return
        target = self._folder
        self.console.clear()
        self.console.append_line(f"Analizando {target}…")

        def _worker() -> None:
            rep = analyze_storage(target)
            self.console.append_line(
                f"Total: {format_bytes(rep.total_bytes)} | Archivos: {rep.file_count} | Carpetas: {rep.dir_count}\n"
            )
            self.console.append_line("== Por Categoría ==")
            for cat, sz in rep.categories.items():
                self.console.append_line(f"  {cat:<20} {format_bytes(sz)}")
            self.console.append_line("\n== Top Carpetas ==")
            for name, sz in rep.top_folders:
                self.console.append_line(f"  {name:<30} {format_bytes(sz)}")
            self.console.append_line("\n== Archivos más pesados ==")
            for path, sz in rep.largest_files:
                self.console.append_line(f"  {format_bytes(sz):>10}  {path}")
            self.console.set_progress(100.0, "Análisis finalizado.", 0.0)

        threading.Thread(target=_worker, daemon=True).start()


class DuplicateFinderView(_FolderPickerBase):
    def __init__(self, get_window) -> None:
        super().__init__(get_window, "Buscador de Duplicados", "Agrupa por tamaño y verifica con SHA-256 real.")
        self._extra_paths: list[str] = []

        act = Adw.ActionRow(title="Buscar / limpiar copias redundantes")
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        box.set_valign(Gtk.Align.CENTER)
        b1 = Gtk.Button(label="Buscar duplicados")
        b1.add_css_class("suggested-action")
        b1.connect("clicked", self._on_scan)
        b2 = Gtk.Button(label="Eliminar copias extra")
        b2.add_css_class("destructive-action")
        b2.connect("clicked", self._on_delete_extras)
        box.append(b1)
        box.append(b2)
        act.add_suffix(box)
        self.top_group.add(act)

        self.console = ConsoleProgressBox(title="Grupos duplicados")
        self.root_box.append(self.console)

    def _on_scan(self, *_args) -> None:
        if not self._folder:
            self.console.append_line("[AVISO] Elige primero una carpeta.")
            return
        target = self._folder
        self.console.clear()

        def _worker() -> None:
            groups, reclaim = find_duplicates(target)
            self._extra_paths = [p for g in groups for p in g.paths[1:]]
            self.console.append_line(f"Grupos duplicados: {len(groups)} | Recuperable: {format_bytes(reclaim)}\n")
            for g in groups:
                self.console.append_line(f"[{format_bytes(g.size_bytes)}] SHA256={g.sha256[:12]}…")
                self.console.append_line(f"   CONSERVAR: {g.paths[0]}")
                for extra in g.paths[1:]:
                    self.console.append_line(f"   COPIA    : {extra}")
            self.console.set_progress(100.0, f"Encontrados {len(groups)} grupos.", 0.0)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_delete_extras(self, *_args) -> None:
        if not self._extra_paths:
            self.console.append_line("[AVISO] No hay duplicados detectados para eliminar.")
            return
        count = len(self._extra_paths)
        confirm_destructive_action(
            self._get_window(),
            "¿Eliminar copias duplicadas?",
            f"Se conservará 1 copia de cada grupo y se eliminarán {count} archivos redundantes.",
            "Eliminar copias",
            self._do_delete,
        )

    def _do_delete(self) -> None:
        deleted, errs = delete_files(self._extra_paths)
        self._extra_paths = []
        self.console.append_line(f"[OK] Eliminados {deleted} duplicados. Errores: {len(errs)}")


class UsbCleanerView(_FolderPickerBase):
    def __init__(self, get_window) -> None:
        super().__init__(get_window, "Limpiador de Basura USB", "Detecta .DS_Store, ._, Thumbs.db, desktop.ini, .Trashes y $RECYCLE.BIN.")
        self._junk_paths: list[str] = []

        act = Adw.ActionRow(title="Acciones de limpieza")
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        box.set_valign(Gtk.Align.CENTER)
        b1 = Gtk.Button(label="Escanear basura")
        b1.add_css_class("suggested-action")
        b1.connect("clicked", self._on_scan)
        b2 = Gtk.Button(label="Limpiar todo")
        b2.add_css_class("destructive-action")
        b2.connect("clicked", self._on_clean)
        box.append(b1)
        box.append(b2)
        act.add_suffix(box)
        self.top_group.add(act)

        self.console = ConsoleProgressBox(title="Elementos basura encontrados")
        self.root_box.append(self.console)

    def _on_scan(self, *_args) -> None:
        if not self._folder:
            self.console.append_line("[AVISO] Elige primero una carpeta.")
            return
        items = scan_usb_junk(self._folder)
        self._junk_paths = [p for p, _ in items]
        self.console.clear()
        self.console.append_line(f"Encontrados {len(items)} elementos de metadatos innecesarios:")
        for p, sz in items:
            self.console.append_line(f"  • {p} ({format_bytes(sz)})")
        self.console.set_progress(100.0, f"{len(items)} elementos detectados", 0.0)

    def _on_clean(self, *_args) -> None:
        if not self._junk_paths:
            self.console.append_line("[AVISO] Escanea primero para localizar basura.")
            return
        deleted, errs = clean_usb_junk(self._junk_paths)
        self._junk_paths = []
        self.console.append_line(f"[OK] Limpiados {deleted} elementos. Errores: {len(errs)}")


class BatchRenamerView(_FolderPickerBase):
    def __init__(self, get_window) -> None:
        super().__init__(get_window, "Renombrado por Lotes", "Previsualiza cambios seguros sin sobrescribir archivos existentes.")
        self._plan: list[RenameOp] = []

        self.prefix_row = Adw.EntryRow(title="Prefijo")
        self.suffix_row = Adw.EntryRow(title="Sufijo (antes de la extensión)")
        self.find_row = Adw.EntryRow(title="Buscar texto")
        self.replace_row = Adw.EntryRow(title="Reemplazar por")
        self.case_row = Adw.ComboRow(title="Mayúsculas / Minúsculas", model=Gtk.StringList.new(["Mantener", "minúsculas", "MAYÚSCULAS", "Título"]))
        self.num_row = Adw.SwitchRow(title="Añadir numeración secuencial (_001, _002…)", active=False)

        for r in (self.prefix_row, self.suffix_row, self.find_row, self.replace_row, self.case_row, self.num_row):
            self.top_group.add(r)

        act = Adw.ActionRow(title="Ejecutar renombrado")
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        box.set_valign(Gtk.Align.CENTER)
        b1 = Gtk.Button(label="Vista previa")
        b1.connect("clicked", self._on_preview)
        b2 = Gtk.Button(label="Aplicar cambios")
        b2.add_css_class("suggested-action")
        b2.connect("clicked", self._on_apply)
        box.append(b1)
        box.append(b2)
        act.add_suffix(box)
        self.top_group.add(act)

        self.console = ConsoleProgressBox(title="Plan de renombrado")
        self.root_box.append(self.console)

    def _on_preview(self, *_args) -> None:
        if not self._folder:
            self.console.append_line("[AVISO] Elige primero una carpeta.")
            return
        case_mode = ["keep", "lower", "upper", "title"][self.case_row.get_selected()]
        self._plan = preview_batch_rename(
            self._folder,
            prefix=self.prefix_row.get_text(),
            suffix=self.suffix_row.get_text(),
            find_text=self.find_row.get_text(),
            replace_text=self.replace_row.get_text(),
            case_mode=case_mode,
            number_seq=self.num_row.get_active(),
        )
        self.console.clear()
        if not self._plan:
            self.console.append_line("Ningún archivo cambiaría con estas reglas.")
            return
        for op in self._plan:
            self.console.append_line(f"  {os.path.basename(op.src)}  ->  {os.path.basename(op.dst)}")
        self.console.set_progress(100.0, f"{len(self._plan)} renombrados propuestos", 0.0)

    def _on_apply(self, *_args) -> None:
        if not self._plan:
            self._on_preview()
        if not self._plan:
            return
        renamed, errs = apply_batch_rename(self._plan)
        self._plan = []
        self.console.append_line(f"[OK] Renombrados {renamed} archivos. Errores: {len(errs)}")
        for e in errs:
            self.console.append_line(f"  [!] {e}")
