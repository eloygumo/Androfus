"""Main GTK4 + Libadwaita application window for Androfus."""

from __future__ import annotations

import json
import os

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from androfus import APP_ID, APP_NAME, HOMEPAGE, __version__  # noqa: E402
from androfus.ui.views.disklab_view import DiskLabView  # noqa: E402
from androfus.ui.views.hardware_view import HardwareLabView  # noqa: E402
from androfus.ui.views.iso_view import IsoFlasherView  # noqa: E402
from androfus.ui.views.multiboot_view import MultiBootView  # noqa: E402


def _state_file_path() -> str:
    config_home = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(config_home, "androfus", "state.json")


def is_welcome_seen() -> bool:
    try:
        with open(_state_file_path(), "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return bool(data.get("welcome_seen", False))
    except (OSError, json.JSONDecodeError, AttributeError):
        return False


def mark_welcome_seen() -> None:
    path = _state_file_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        data: dict[str, object] = {}
        if os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8") as fh:
                    loaded = json.load(fh)
                if isinstance(loaded, dict):
                    data = loaded
            except (OSError, json.JSONDecodeError):
                data = {}
        data["welcome_seen"] = True
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
    except OSError:
        pass


class AndrofusWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application) -> None:
        super().__init__(application=app, title=APP_NAME, default_width=980, default_height=740)

        toolbar_view = Adw.ToolbarView()
        self.set_content(toolbar_view)

        self.stack = Adw.ViewStack()

        self.iso_view = IsoFlasherView(lambda: self)
        self.multiboot_view = MultiBootView(lambda: self)
        self.disklab_view = DiskLabView(lambda: self)
        self.hardware_view = HardwareLabView(lambda: self)

        p1 = self.stack.add_titled(self.iso_view, "iso", "ISO a USB")
        p1.set_icon_name("media-optical-symbolic")

        p2 = self.stack.add_titled(self.multiboot_view, "multiboot", "MultiBoot")
        p2.set_icon_name("drive-multidisk-symbolic")

        p3 = self.stack.add_titled(self.disklab_view, "disklab", "Discos y Hash")
        p3.set_icon_name("drive-harddisk-usb-symbolic")

        p4 = self.stack.add_titled(self.hardware_view, "hardware", "UART / ADB")
        p4.set_icon_name("utilities-terminal-symbolic")

        header = Adw.HeaderBar()
        switcher = Adw.ViewSwitcher(stack=self.stack, policy=Adw.ViewSwitcherPolicy.WIDE)
        header.set_title_widget(switcher)

        menu = Gio.Menu()
        menu.append("Welcome Screen", "app.welcome")
        menu.append("Acerca de Androfus", "app.about")
        menu_btn = Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu)
        header.pack_end(menu_btn)

        toolbar_view.add_top_bar(header)
        toolbar_view.set_content(self.stack)

        bottom_bar = Adw.ViewSwitcherBar(stack=self.stack)
        toolbar_view.add_bottom_bar(bottom_bar)

        self.connect("close-request", self._on_close)

        if not is_welcome_seen():
            GLib.idle_add(self._show_first_run_welcome)

    def _show_first_run_welcome(self) -> bool:
        self.show_welcome_dialog()
        return False

    def show_welcome_dialog(self) -> None:
        """Present the Obsidian Emerald welcome screen with quick-launch rows."""
        use_adw_dialog = hasattr(Adw, "Dialog")
        if use_adw_dialog:
            dlg: Gtk.Widget = Adw.Dialog(title=f"Welcome to {APP_NAME}", content_width=520, content_height=540)
            close_fn = dlg.close
        else:
            dlg = Adw.Window(
                transient_for=self,
                modal=True,
                title=f"Welcome to {APP_NAME}",
                default_width=520,
                default_height=540,
            )
            close_fn = dlg.close

        def _dismiss(*_args) -> None:
            mark_welcome_seen()
            close_fn()

        tv = Adw.ToolbarView()
        hb = Adw.HeaderBar()
        if not use_adw_dialog:
            hb.set_show_end_title_buttons(True)
        tv.add_top_bar(hb)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin_top=14, margin_bottom=20, margin_start=20, margin_end=20)

        hero = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        hero.add_css_class("androfus-card")
        title_lbl = Gtk.Label(label="Welcome to Androfus for Linux", xalign=0.0, wrap=True)
        title_lbl.add_css_class("androfus-welcome-title")
        sub_lbl = Gtk.Label(
            label="Open-source Bootable USB Creator, Androy MultiBoot Studio, Disk Lab & UART/ADB Toolkit.",
            xalign=0.0,
            wrap=True,
        )
        sub_lbl.add_css_class("androfus-welcome-subtitle")
        tip_lbl = Gtk.Label(
            label="Tip: Run 'androfus --menu' for interactive terminal mode or 'androfus help' anytime.",
            xalign=0.0,
            wrap=True,
        )
        tip_lbl.add_css_class("dim-label")
        hero.append(title_lbl)
        hero.append(sub_lbl)
        hero.append(tip_lbl)
        box.append(hero)

        nav_group = Adw.PreferencesGroup(title="Quick Start — Choose a workspace")
        quick_items = [
            ("iso", "ISO to USB Flasher", "Linux RAW DD & Windows 10/11 (Split WIM + Bypass)", "media-optical-symbolic"),
            ("multiboot", "Androy MultiBoot Studio", "GRUB2 UEFI + Legacy BIOS multi-ISO drive", "drive-multidisk-symbolic"),
            ("disklab", "Disk Lab & Checksums", "Format USB, SHA-256/512/MD5, bad-sector scan & 1:1 IMG", "drive-harddisk-usb-symbolic"),
            ("hardware", "Hardware Lab (UART / ADB)", "Serial UART console and ADB/Fastboot tools", "utilities-terminal-symbolic"),
        ]
        for page_id, row_title, row_sub, icon_name in quick_items:
            row = Adw.ActionRow(title=row_title, subtitle=row_sub, activatable=True)
            row.add_prefix(Gtk.Image.new_from_icon_name(icon_name))
            row.add_suffix(Gtk.Image.new_from_icon_name("go-next-symbolic"))

            def _on_row(_row: Adw.ActionRow, target: str = page_id) -> None:
                self.stack.set_visible_child_name(target)
                _dismiss()

            row.connect("activated", _on_row)
            nav_group.add(row)
        box.append(nav_group)

        safety = Gtk.Label(
            label="Protected by Polkit (pkexec): system disks hosting /, /boot, or /home are blocked automatically.",
            xalign=0.0,
            wrap=True,
        )
        safety.add_css_class("dim-label")
        box.append(safety)

        start_btn = Gtk.Button(label="Get Started", halign=Gtk.Align.END)
        start_btn.add_css_class("suggested-action")
        start_btn.add_css_class("pill")
        start_btn.connect("clicked", _dismiss)
        box.append(start_btn)

        scroll = Gtk.ScrolledWindow(vexpand=True)
        scroll.set_child(box)
        tv.set_content(scroll)

        if use_adw_dialog:
            dlg.set_child(tv)
            dlg.connect("closed", lambda *_: mark_welcome_seen())
            dlg.present(self)
        else:
            dlg.set_content(tv)
            dlg.connect("close-request", lambda *_: mark_welcome_seen() or False)
            dlg.present()

    def _on_close(self, *_args) -> bool:
        self.hardware_view.cleanup()
        return False


class AndrofusApp(Adw.Application):
    def __init__(self) -> None:
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        welcome_action = Gio.SimpleAction.new("welcome", None)
        welcome_action.connect("activate", self._on_welcome)
        self.add_action(welcome_action)

        about_action = Gio.SimpleAction.new("about", None)
        about_action.connect("activate", self._on_about)
        self.add_action(about_action)

    def do_startup(self) -> None:  # noqa: N802
        Adw.Application.do_startup(self)
        style_mgr = Adw.StyleManager.get_default()
        style_mgr.set_color_scheme(Adw.ColorScheme.FORCE_DARK)

        css_path = os.path.join(os.path.dirname(__file__), "style.css")
        if os.path.isfile(css_path):
            provider = Gtk.CssProvider()
            provider.load_from_path(css_path)
            display = Gdk.Display.get_default()
            if display is not None:
                Gtk.StyleContext.add_provider_for_display(
                    display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
                )

    def do_activate(self) -> None:  # noqa: N802
        win = self.props.active_window
        if not win:
            win = AndrofusWindow(self)
        win.present()

    def _on_welcome(self, *_args) -> None:
        win = self.props.active_window
        if isinstance(win, AndrofusWindow):
            win.show_welcome_dialog()

    def _on_about(self, *_args) -> None:
        parent = self.props.active_window
        if hasattr(Adw, "AboutDialog"):
            dlg = Adw.AboutDialog(
                application_name=APP_NAME,
                application_icon=APP_ID,
                developer_name="eloygumo",
                version=__version__,
                website=HOMEPAGE,
                issue_url=f"{HOMEPAGE}/issues",
                license_type=Gtk.License.GPL_3_0,
                comments="Creador de USB booteables, Androy MultiBoot, Laboratorio de Discos y consola UART/ADB para Linux.",
            )
            dlg.present(parent)
        else:
            win = Adw.AboutWindow(
                transient_for=parent,
                application_name=APP_NAME,
                application_icon=APP_ID,
                developer_name="eloygumo",
                version=__version__,
                website=HOMEPAGE,
                issue_url=f"{HOMEPAGE}/issues",
                license_type=Gtk.License.GPL_3_0,
            )
            win.present()


def run_gui(argv: list[str]) -> int:
    app = AndrofusApp()
    return app.run(argv)
