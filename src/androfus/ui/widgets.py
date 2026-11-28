"""Shared GTK4 / Libadwaita widgets and confirmation dialogs."""

from __future__ import annotations

from typing import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk  # noqa: E402

from androfus.core.disks import BlockDevice, list_usb_disks  # noqa: E402
from androfus.core.i18n import tr as _  # noqa: E402


class UsbSelectorGroup(Adw.PreferencesGroup):
    """Reusable USB device picker row with live refresh and safety status."""

    def __init__(self, title: str | None = None) -> None:
        super().__init__(title=title or _("Target USB Drive"))
        self._devices: list[BlockDevice] = []
        self._model = Gtk.StringList.new([])

        self.combo_row = Adw.ComboRow(
            title=_("Removable USB drive"),
            subtitle=_("Only removable USB/MMC drives are shown to protect internal OS disks"),
            model=self._model,
        )

        refresh_btn = Gtk.Button.new_from_icon_name("view-refresh-symbolic")
        refresh_btn.set_valign(Gtk.Align.CENTER)
        refresh_btn.set_tooltip_text(_("Refresh USB drives"))
        refresh_btn.add_css_class("flat")
        refresh_btn.connect("clicked", lambda *_: self.refresh())
        self.combo_row.add_suffix(refresh_btn)

        self.add(self.combo_row)
        self.refresh()

    def refresh(self) -> list[BlockDevice]:
        try:
            self._devices = list_usb_disks()
        except Exception:  # noqa: BLE001
            self._devices = []

        self._model.splice(0, self._model.get_n_items(), [])
        if not self._devices:
            self._model.append(_("No USB drives detected — plug in a drive and click refresh"))
            self.combo_row.set_selected(0)
        else:
            for dev in self._devices:
                self._model.append(dev.display_name)
            self.combo_row.set_selected(0)
        return self._devices

    def get_selected_device(self) -> BlockDevice | None:
        if not self._devices:
            return None
        idx = self.combo_row.get_selected()
        if 0 <= idx < len(self._devices):
            return self._devices[idx]
        return None


class ConsoleProgressBox(Gtk.Box):
    """Progress bar + scrollable monospace log box with thread-safe update helpers."""

    def __init__(self, title: str | None = None) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.add_css_class("androfus-card")

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.status_label = Gtk.Label(label=title or _("Activity Log"), xalign=0.0, hexpand=True)
        self.status_label.add_css_class("heading")
        self.speed_label = Gtk.Label(label="", xalign=1.0)
        self.speed_label.add_css_class("dim-label")
        header.append(self.status_label)
        header.append(self.speed_label)
        self.append(header)

        self.progress_bar = Gtk.ProgressBar(show_text=True)
        self.progress_bar.set_fraction(0.0)
        self.progress_bar.set_text(_("Ready"))
        self.append(self.progress_bar)

        scrolled = Gtk.ScrolledWindow(min_content_height=130, vexpand=False)
        scrolled.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        self.text_view = Gtk.TextView(editable=False, cursor_visible=False, monospace=True)
        self.text_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.text_view.add_css_class("androfus-console")
        self._buffer = self.text_view.get_buffer()
        scrolled.set_child(self.text_view)
        self.append(scrolled)

    def clear(self) -> None:
        GLib.idle_add(self._clear_ui)

    def _clear_ui(self) -> bool:
        self._buffer.set_text("")
        self.progress_bar.set_fraction(0.0)
        self.progress_bar.set_text(_("Starting..."))
        self.speed_label.set_text("")
        return False

    def append_line(self, text: str) -> None:
        GLib.idle_add(self._append_ui, text)

    def _append_ui(self, text: str) -> bool:
        end_iter = self._buffer.get_end_iter()
        self._buffer.insert(end_iter, text + "\n")
        mark = self._buffer.create_mark(None, self._buffer.get_end_iter(), False)
        self.text_view.scroll_to_mark(mark, 0.0, True, 0.0, 1.0)
        return False

    def set_progress(self, percent: float, message: str, speed_mb_s: float = 0.0) -> None:
        GLib.idle_add(self._progress_ui, percent, message, speed_mb_s)

    def _progress_ui(self, percent: float, message: str, speed_mb_s: float) -> bool:
        frac = max(0.0, min(1.0, percent / 100.0))
        self.progress_bar.set_fraction(frac)
        self.progress_bar.set_text(f"{percent:.0f}% — {message}")
        self.status_label.set_text(message)
        self.speed_label.set_text(f"{speed_mb_s:.1f} MiB/s" if speed_mb_s > 0 else "")
        return False


def confirm_destructive_action(
    parent: Gtk.Window | None,
    title: str,
    body: str,
    confirm_label: str,
    on_confirm: Callable[[], None],
) -> None:
    """Show a Libadwaita confirmation dialog before erasing a USB drive."""
    if hasattr(Adw, "AlertDialog"):
        dialog = Adw.AlertDialog(heading=title, body=body)
        dialog.add_response("cancel", _("Cancel"))
        dialog.add_response("confirm", confirm_label)
        dialog.set_response_appearance("confirm", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")

        def _on_response(_dlg: Adw.AlertDialog, response: str) -> None:
            if response == "confirm":
                on_confirm()

        dialog.connect("response", _on_response)
        dialog.present(parent)
    else:
        dialog = Adw.MessageDialog(transient_for=parent, heading=title, body=body)
        dialog.add_response("cancel", _("Cancel"))
        dialog.add_response("confirm", confirm_label)
        dialog.set_response_appearance("confirm", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")

        def _on_resp(_dlg: Adw.MessageDialog, response: str) -> None:
            if response == "confirm":
                on_confirm()

        dialog.connect("response", _on_resp)
        dialog.present()
