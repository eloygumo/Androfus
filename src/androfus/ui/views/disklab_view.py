"""Disk Lab view: USB formatter, hash checksum verifier, bad-sectors scanner & 1:1 IMG cloner."""

from __future__ import annotations

import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from androfus.core.iso import compute_checksum  # noqa: E402
from androfus.core.privileged import run_privileged_helper  # noqa: E402
from androfus.ui.widgets import (  # noqa: E402
    ConsoleProgressBox,
    UsbSelectorGroup,
    confirm_destructive_action,
)


class DiskLabView(Gtk.ScrolledWindow):
    """Tab for formatting USB drives, checking hashes, scanning bad blocks, and 1:1 cloning."""

    def __init__(self, get_window) -> None:
        super().__init__(vexpand=True, hexpand=True)
        self._get_window = get_window
        self._hash_file: str | None = None
        self._busy = False

        clamp = Adw.Clamp(maximum_size=820, margin_top=18, margin_bottom=24, margin_start=16, margin_end=16)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        clamp.set_child(root)
        self.set_child(clamp)

        # USB Picker
        self.usb_group = UsbSelectorGroup(title="Unidad USB activa")
        root.append(self.usb_group)

        # Section A: Formatter
        fmt_group = Adw.PreferencesGroup(title="Formateador de almacenamiento USB")
        self.fs_row = Adw.ComboRow(
            title="Sistema de archivos",
            model=Gtk.StringList.new(["exFAT", "FAT32", "NTFS", "ext4"]),
        )
        fmt_group.add(self.fs_row)

        self.scheme_row = Adw.ComboRow(
            title="Tabla de particiones",
            model=Gtk.StringList.new(["GPT", "MBR"]),
        )
        fmt_group.add(self.scheme_row)

        self.label_row = Adw.EntryRow(title="Etiqueta de volumen")
        self.label_row.set_text("ANDROFUS")
        fmt_group.add(self.label_row)

        self.full_wipe_row = Adw.SwitchRow(
            title="Limpieza profunda inicial",
            subtitle="Sobrescribe con ceros los primeros 32 MiB antes de particionar",
            active=False,
        )
        fmt_group.add(self.full_wipe_row)

        self.dry_run_row = Adw.SwitchRow(
            title="Modo simulación (--dry-run)",
            active=False,
        )
        fmt_group.add(self.dry_run_row)

        fmt_action = Adw.ActionRow(title="Aplicar formato al USB")
        self.fmt_btn = Gtk.Button(label="Formatear USB")
        self.fmt_btn.set_valign(Gtk.Align.CENTER)
        self.fmt_btn.add_css_class("destructive-action")
        self.fmt_btn.connect("clicked", self._on_format_clicked)
        fmt_action.add_suffix(self.fmt_btn)
        fmt_group.add(fmt_action)
        root.append(fmt_group)

        # Section B: Bad sectors & 1:1 clone
        diag_group = Adw.PreferencesGroup(title="Diagnóstico y clonación 1:1")
        scan_row = Adw.ActionRow(
            title="Escáner de sectores defectuosos (solo lectura)",
            subtitle="Lee la memoria USB bloque a bloque para detectar sectores dañados sin borrar datos",
        )
        self.scan_btn = Gtk.Button(label="Escanear bloques")
        self.scan_btn.set_valign(Gtk.Align.CENTER)
        self.scan_btn.connect("clicked", self._on_scan_clicked)
        scan_row.add_suffix(self.scan_btn)
        diag_group.add(scan_row)

        clone_row = Adw.ActionRow(
            title="Clonar USB 1:1 a archivo .img",
            subtitle="Genera una copia exacta bit a bit de la unidad USB completa",
        )
        self.clone_btn = Gtk.Button(label="Clonar a .img…")
        self.clone_btn.set_valign(Gtk.Align.CENTER)
        self.clone_btn.connect("clicked", self._on_clone_clicked)
        clone_row.add_suffix(self.clone_btn)
        diag_group.add(clone_row)
        root.append(diag_group)

        # Section C: Hash verifier
        hash_group = Adw.PreferencesGroup(title="Verificador de integridad (SHA-256 / SHA-512 / MD5)")
        self.hash_file_row = Adw.ActionRow(title="Archivo a verificar", subtitle="Ningún archivo seleccionado")
        pick_hash_btn = Gtk.Button(label="Elegir archivo…")
        pick_hash_btn.set_valign(Gtk.Align.CENTER)
        pick_hash_btn.connect("clicked", self._on_pick_hash_file)
        self.hash_file_row.add_suffix(pick_hash_btn)
        hash_group.add(self.hash_file_row)

        self.algo_row = Adw.ComboRow(
            title="Algoritmo",
            model=Gtk.StringList.new(["SHA-256", "SHA-512", "MD5", "SHA-1"]),
        )
        hash_group.add(self.algo_row)

        self.expected_row = Adw.EntryRow(title="Hash esperado (opcional para comparar)")
        hash_group.add(self.expected_row)

        calc_row = Adw.ActionRow(title="Resultado del hash")
        self.hash_result_badge = Gtk.Label(label="Pendiente")
        self.hash_result_badge.set_valign(Gtk.Align.CENTER)
        self.hash_result_badge.add_css_class("androfus-badge")
        calc_btn = Gtk.Button(label="Calcular hash")
        calc_btn.set_valign(Gtk.Align.CENTER)
        calc_btn.add_css_class("suggested-action")
        calc_btn.connect("clicked", self._on_calc_hash)
        calc_row.add_suffix(self.hash_result_badge)
        calc_row.add_suffix(calc_btn)
        hash_group.add(calc_row)
        root.append(hash_group)

        self.console = ConsoleProgressBox(title="Salida del Laboratorio de Discos")
        root.append(self.console)

    def _run_helper(self, args: list[str]) -> None:
        self._busy = True
        self.console.clear()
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
                self.console.set_progress(100.0, "Operación completada.", 0.0)
                self.console.append_line(f"[OK] {result.get('data')}")
            else:
                self.console.set_progress(0.0, f"Error ({code})", 0.0)
                self.console.append_line(f"[ERROR] {err}")
            GLib.idle_add(self._set_idle)

        threading.Thread(target=_worker, daemon=True).start()

    def _set_idle(self) -> bool:
        self._busy = False
        self.usb_group.refresh()
        return False

    def _on_format_clicked(self, *_args) -> None:
        if self._busy:
            return
        dry = self.dry_run_row.get_active()
        dev = self.usb_group.get_selected_device()
        if dev is None and not dry:
            self.console.append_line("[AVISO] No hay unidad USB seleccionada.")
            return
        dev_path = dev.path if dev else "/dev/sdX_simulado"
        fs = ["exfat", "fat32", "ntfs", "ext4"][self.fs_row.get_selected()]
        scheme = ["gpt", "mbr"][self.scheme_row.get_selected()]
        label = self.label_row.get_text().strip() or "ANDROFUS"
        args = ["format", "--device", dev_path, "--fs", fs, "--scheme", scheme, "--label", label]
        if self.full_wipe_row.get_active():
            args.append("--full-wipe")
        if dry:
            args.append("--dry-run")
            self._run_helper(args)
            return

        confirm_destructive_action(
            self._get_window(),
            "¿Formatear unidad USB?",
            f"Se borrarán todos los archivos en {dev.display_name} y se formateará en {fs.upper()}.",
            "Formatear",
            lambda: self._run_helper(args),
        )

    def _on_scan_clicked(self, *_args) -> None:
        if self._busy:
            return
        dry = self.dry_run_row.get_active()
        dev = self.usb_group.get_selected_device()
        if dev is None and not dry:
            self.console.append_line("[AVISO] Conecta un USB para escanear.")
            return
        args = ["scan-badblocks", "--device", dev.path if dev else "/dev/sdX_simulado"]
        if dry:
            args.append("--dry-run")
        self._run_helper(args)

    def _on_clone_clicked(self, *_args) -> None:
        if self._busy:
            return
        dry = self.dry_run_row.get_active()
        dev = self.usb_group.get_selected_device()
        if dev is None and not dry:
            self.console.append_line("[AVISO] Conecta un USB para clonar.")
            return
        dialog = Gtk.FileDialog(title="Guardar copia 1:1 (.img)", initial_name="androfus_backup.img")
        dialog.save(
            self._get_window(),
            None,
            lambda d, res: self._handle_clone_save(d, res, dev.path if dev else "/dev/sdX_simulado", dry),
        )

    def _handle_clone_save(self, dialog: Gtk.FileDialog, res: Gio.AsyncResult, dev_path: str, dry: bool) -> None:
        try:
            gfile = dialog.save_finish(res)
        except GLib.Error:
            return
        if gfile is None or not gfile.get_path():
            return
        args = ["clone-to-img", "--device", dev_path, "--output", gfile.get_path()]
        if dry:
            args.append("--dry-run")
        self._run_helper(args)

    def _on_pick_hash_file(self, *_args) -> None:
        dialog = Gtk.FileDialog(title="Elegir archivo para calcular hash")
        dialog.open(self._get_window(), None, self._handle_hash_pick)

    def _handle_hash_pick(self, dialog: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
        try:
            gfile = dialog.open_finish(res)
        except GLib.Error:
            return
        if gfile is None or not gfile.get_path():
            return
        self._hash_file = gfile.get_path()
        self.hash_file_row.set_subtitle(self._hash_file)

    def _on_calc_hash(self, *_args) -> None:
        if not self._hash_file:
            self.console.append_line("[AVISO] Selecciona primero un archivo para calcular el hash.")
            return
        algo = ["sha256", "sha512", "md5", "sha1"][self.algo_row.get_selected()]
        expected = self.expected_row.get_text().strip().lower()
        target = self._hash_file
        self.console.clear()
        self.console.append_line(f"Calculando {algo.upper()} de {target}…")

        def _worker() -> None:
            try:
                digest = compute_checksum(
                    target,
                    algo,
                    progress_cb=lambda pct, done, tot: self.console.set_progress(
                        pct, f"Calculando {algo.upper()} ({pct:.0f}%)", 0.0
                    ),
                )
                self.console.append_line(f"{algo.upper()}: {digest}")
                if expected:
                    match = digest.lower() == expected
                    badge_txt = "COINCIDE" if match else "NO COINCIDE"
                    self.console.append_line(f"Comparación: {badge_txt}")
                    GLib.idle_add(self._update_hash_badge, badge_txt, match)
                else:
                    GLib.idle_add(self._update_hash_badge, "Calculado", True)
                self.console.set_progress(100.0, "Hash calculado correctamente.", 0.0)
            except Exception as exc:  # noqa: BLE001
                self.console.append_line(f"[ERROR] {exc}")

        threading.Thread(target=_worker, daemon=True).start()

    def _update_hash_badge(self, text: str, ok: bool) -> bool:
        self.hash_result_badge.set_label(text)
        self.hash_result_badge.remove_css_class("androfus-badge")
        self.hash_result_badge.remove_css_class("androfus-warn-badge")
        self.hash_result_badge.add_css_class("androfus-badge" if ok else "androfus-warn-badge")
        return False
