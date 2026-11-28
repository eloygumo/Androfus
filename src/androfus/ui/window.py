"""Main GTK4 + Libadwaita application window for Androfus."""

from __future__ import annotations

import os

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, Gtk  # noqa: E402

from androfus import APP_ID, APP_NAME, HOMEPAGE, __version__  # noqa: E402
from androfus.ui.views.disklab_view import DiskLabView  # noqa: E402
from androfus.ui.views.hardware_view import HardwareLabView  # noqa: E402
from androfus.ui.views.iso_view import IsoFlasherView  # noqa: E402
from androfus.ui.views.multiboot_view import MultiBootView  # noqa: E402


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
        menu.append("Acerca de Androfus", "app.about")
        menu_btn = Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu)
        header.pack_end(menu_btn)

        toolbar_view.add_top_bar(header)
        toolbar_view.set_content(self.stack)

        bottom_bar = Adw.ViewSwitcherBar(stack=self.stack)
        toolbar_view.add_bottom_bar(bottom_bar)

        self.connect("close-request", self._on_close)

    def _on_close(self, *_args) -> bool:
        self.hardware_view.cleanup()
        return False


class AndrofusApp(Adw.Application):
    def __init__(self) -> None:
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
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
