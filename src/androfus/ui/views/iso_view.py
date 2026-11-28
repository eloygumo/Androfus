"""Grabador ISO a USB view (Linux Hybrid DD & Windows 10/11 UEFI/BIOS)."""

from __future__ import annotations

import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from androfus.core.disks import format_bytes  # noqa: E402
from androfus.core.iso import IsoInfo, inspect_image  # noqa: E402
from androfus.core.privileged import run_privileged_helper  # noqa: E402
from androfus.ui.widgets import (  # noqa: E402
    ConsoleProgressBox,
    UsbSelectorGroup,
    confirm_destructive_action,
)


class IsoFlasherView(Gtk.ScrolledWindow):
    """Main tab for flashing Linux / Rescue / Windows 10-11 ISOs to USB."""

    def __init__(self, get_window) -> None:
        super().__init__(vexpand=True, hexpand=True)
        self._get_window = get_window
        self._iso_path: str | None = None
        self._iso_info: IsoInfo | None = None
        self._busy = False

        clamp = Adw.Clamp(maximum_size=820, margin_top=18, margin_bottom=24, margin_start=16, margin_end=16)
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        clamp.set_child(root)
        self.set_child(clamp)

        # 1. USB Selector
        self.usb_group = UsbSelectorGroup(title="1. Unidad USB de destino")
        root.append(self.usb_group)

        # 2. ISO Selector
        iso_group = Adw.PreferencesGroup(title="2. Imagen ISO / IMG")
        self.iso_row = Adw.ActionRow(
            title="Ninguna imagen seleccionada",
            subtitle="Compatible con Debian, Ubuntu, Fedora, Arch, Kali, Tails, Clonezilla y Windows 10/11",
        )
        pick_btn = Gtk.Button(label="Seleccionar ISO…")
        pick_btn.set_valign(Gtk.Align.CENTER)
        pick_btn.add_css_class("suggested-action")
        pick_btn.connect("clicked", self._on_pick_iso)
        self.iso_row.add_suffix(pick_btn)
        iso_group.add(self.iso_row)

        self.badge_row = Adw.ActionRow(title="Análisis de imagen", subtitle="Selecciona una ISO para analizarla")
        self.kind_badge = Gtk.Label(label="Sin analizar")
        self.kind_badge.set_valign(Gtk.Align.CENTER)
        self.kind_badge.add_css_class("androfus-badge")
        self.badge_row.add_suffix(self.kind_badge)
        iso_group.add(self.badge_row)
        root.append(iso_group)

        # 3. Options
        opts_group = Adw.PreferencesGroup(title="3. Configuración de grabación")

        self.mode_row = Adw.ComboRow(
            title="Modo de grabación",
            subtitle="DD directo para ISOs Linux/Rescate; Modo Windows para ISOs Windows 10/11",
            model=Gtk.StringList.new([
                "Imagen RAW directa (DD — Linux / Rescate)",
                "Instalador Windows 10/11 (UEFI/BIOS + Split WIM)",
            ]),
        )
        self.mode_row.connect("notify::selected", self._on_mode_changed)
        opts_group.add(self.mode_row)

        self.scheme_row = Adw.ComboRow(
            title="Esquema de partición (Modo Windows)",
            model=Gtk.StringList.new(["GPT (UEFI moderno — Recomendado)", "MBR (Legacy BIOS + UEFI)"]),
        )
        opts_group.add(self.scheme_row)

        self.label_row = Adw.EntryRow(title="Etiqueta del volumen (Modo Windows)")
        self.label_row.set_text("ANDROFUS_WIN")
        opts_group.add(self.label_row)

        self.bypass_row = Adw.SwitchRow(
            title="Bypass de requisitos Windows 11",
            subtitle="Inyecta autounattend.xml para omitir TPM 2.0, Secure Boot, RAM y cuenta Microsoft",
            active=True,
        )
        opts_group.add(self.bypass_row)

        self.verify_row = Adw.SwitchRow(
            title="Verificar integridad SHA-256 tras grabar (Modo DD)",
            subtitle="Relee el USB al terminar para confirmar cero errores de escritura",
            active=False,
        )
        opts_group.add(self.verify_row)

        self.dry_run_row = Adw.SwitchRow(
            title="Modo simulación (--dry-run)",
            subtitle="Prueba el flujo completo sin escribir ni borrar ningún dato del USB",
            active=False,
        )
        opts_group.add(self.dry_run_row)
        root.append(opts_group)

        self._on_mode_changed()

        # Action buttons
        action_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12, halign=Gtk.Align.END)
        self.flash_btn = Gtk.Button(label="Crear USB Booteable")
        self.flash_btn.add_css_class("suggested-action")
        self.flash_btn.add_css_class("pill")
        self.flash_btn.connect("clicked", self._on_flash_clicked)
        action_bar.append(self.flash_btn)
        root.append(action_bar)

        # Live console
        self.console = ConsoleProgressBox(title="Estado de grabación")
        root.append(self.console)

    def _on_mode_changed(self, *_args) -> None:
        is_windows = self.mode_row.get_selected() == 1
        self.scheme_row.set_visible(is_windows)
        self.label_row.set_visible(is_windows)
        self.bypass_row.set_visible(is_windows)
        self.verify_row.set_visible(not is_windows)

    def _on_pick_iso(self, *_args) -> None:
        dialog = Gtk.FileDialog(title="Seleccionar archivo ISO o IMG")
        ff = Gtk.FileFilter()
        ff.set_name("Imágenes ISO / IMG (*.iso, *.img)")
        ff.add_pattern("*.iso")
        ff.add_pattern("*.ISO")
        ff.add_pattern("*.img")
        ff.add_pattern("*.IMG")
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(ff)
        dialog.set_filters(filters)
        dialog.open(self._get_window(), None, self._on_iso_selected)

    def _on_iso_selected(self, dialog: Gtk.FileDialog, result: Gio.AsyncResult) -> None:
        try:
            gfile = dialog.open_finish(result)
        except GLib.Error:
            return
        if gfile is None:
            return
        path = gfile.get_path()
        if not path:
            return
        self._iso_path = path
        self.iso_row.set_title(gfile.get_basename() or path)
        self.iso_row.set_subtitle(path)
        self.kind_badge.set_label("Analizando…")

        def _inspect() -> None:
            try:
                info = inspect_image(path)
            except Exception as exc:  # noqa: BLE001
                GLib.idle_add(self.badge_row.set_subtitle, f"Error: {exc}")
                return
            GLib.idle_add(self._apply_iso_info, info)

        threading.Thread(target=_inspect, daemon=True).start()

    def _apply_iso_info(self, info: IsoInfo) -> bool:
        self._iso_info = info
        self.badge_row.set_subtitle(f"{info.summary} — {format_bytes(info.size_bytes)}")
        self.kind_badge.set_label(info.kind.upper())
        if info.recommended_mode == "windows":
            self.mode_row.set_selected(1)
        else:
            self.mode_row.set_selected(0)
        return False

    def _on_flash_clicked(self, *_args) -> None:
        if self._busy:
            return
        if not self._iso_path:
            self.console.append_line("[AVISO] Selecciona primero una imagen ISO o IMG.")
            return

        dry_run = self.dry_run_row.get_active()
        dev = self.usb_group.get_selected_device()
        if dev is None and not dry_run:
            self.console.append_line("[AVISO] No hay ninguna unidad USB conectada.")
            return

        dev_path = dev.path if dev else "/dev/sdX_simulado"
        dev_desc = dev.display_name if dev else "Simulación (--dry-run)"

        if dry_run:
            self._start_flash(dev_path, dry_run=True)
            return

        confirm_destructive_action(
            self._get_window(),
            "¿Borrar completamente esta memoria USB?",
            f"Todos los datos de {dev_desc} se perderán permanentemente y se escribirá:\n{self._iso_path}",
            "Sí, grabar USB",
            lambda: self._start_flash(dev_path, dry_run=False),
        )

    def _start_flash(self, device_path: str, dry_run: bool) -> None:
        self._busy = True
        self.flash_btn.set_sensitive(False)
        self.console.clear()

        is_windows = self.mode_row.get_selected() == 1
        assert self._iso_path is not None

        if is_windows:
            scheme = "gpt" if self.scheme_row.get_selected() == 0 else "mbr"
            label = self.label_row.get_text().strip() or "ANDROFUS_WIN"
            args = [
                "flash-windows",
                "--iso", self._iso_path,
                "--device", device_path,
                "--scheme", scheme,
                "--label", label,
            ]
            if not self.bypass_row.get_active():
                args.append("--no-bypass")
        else:
            args = ["flash-raw", "--iso", self._iso_path, "--device", device_path]
            if self.verify_row.get_active():
                args.append("--verify")

        if dry_run:
            args.append("--dry-run")

        self.console.append_line(f"$ androfus-helper {' '.join(args)}")

        def _worker() -> None:
            def _on_event(ev: dict) -> None:
                etype = ev.get("type")
                if etype == "progress":
                    self.console.set_progress(
                        float(ev.get("percent", 0.0)),
                        str(ev.get("message", "")),
                        float(ev.get("speed_mb_s", 0.0)),
                    )
                    self.console.append_line(f"[{ev.get('percent', 0):.0f}%] {ev.get('message', '')}")
                elif etype == "log":
                    self.console.append_line(str(ev.get("message", "")))

            code, result, err = run_privileged_helper(args, on_event=_on_event)
            if code == 0 and result and result.get("ok"):
                self.console.set_progress(100.0, "Operación completada correctamente.", 0.0)
                self.console.append_line("[OK] Grabación finalizada con éxito.")
            else:
                self.console.set_progress(0.0, f"Error (código {code})", 0.0)
                self.console.append_line(f"[ERROR] {err or 'Fallo inesperado.'}")
            GLib.idle_add(self._finish_flash)

        threading.Thread(target=_worker, daemon=True).start()

    def _finish_flash(self) -> bool:
        self._busy = False
        self.flash_btn.set_sensitive(True)
        self.usb_group.refresh()
        return False
