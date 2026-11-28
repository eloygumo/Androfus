"""Main GTK4 + Libadwaita application window wiring all 15 USB Suite modules, i18n & customizable brand."""

from __future__ import annotations

import json
import os

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from androfus import APP_ID, HOMEPAGE, __version__  # noqa: E402
from androfus.core.config import get_app_name  # noqa: E402
from androfus.core.i18n import tr as _  # noqa: E402
from androfus.core.task_queue import TaskQueueManager  # noqa: E402
from androfus.ui.views.advanced_storage_view import AdvancedStorageView  # noqa: E402
from androfus.ui.views.backup_view import BackupView  # noqa: E402
from androfus.ui.views.benchmark_view import BenchmarkView  # noqa: E402
from androfus.ui.views.boot_extras_view import OsDownloaderView  # noqa: E402
from androfus.ui.views.diagnostics_view import DiagnosticsView  # noqa: E402
from androfus.ui.views.format_view import FormatView  # noqa: E402
from androfus.ui.views.home_view import TOOL_REGISTRY, HomeDashboardView, ToolEntry  # noqa: E402
from androfus.ui.views.iso_view import IsoFlasherView  # noqa: E402
from androfus.ui.views.management_view import ManagementView  # noqa: E402
from androfus.ui.views.multiboot_view import MultiBootView  # noqa: E402
from androfus.ui.views.partition_view import PartitionManagerView  # noqa: E402
from androfus.ui.views.recovery_view import RecoveryView  # noqa: E402
from androfus.ui.views.security_net_view import SecurityNetView  # noqa: E402
from androfus.ui.views.serial_dev_view import SerialDevView  # noqa: E402
from androfus.ui.views.usb_inspector_view import UsbInspectorMonitorView  # noqa: E402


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


class _SidebarToolRow(Gtk.ListBoxRow):
    def __init__(self, entry: ToolEntry) -> None:
        super().__init__()
        self.entry = entry
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10, margin_top=7, margin_bottom=7, margin_start=10, margin_end=10)
        icon = Gtk.Image.new_from_icon_name(entry.icon_name)
        lbl = Gtk.Label(label=_(entry.title), xalign=0.0, hexpand=True)
        lbl.set_ellipsize(3)  # PANGO_ELLIPSIZE_END
        box.append(icon)
        box.append(lbl)
        self.set_child(box)


class _SidebarSectionHeader(Gtk.ListBoxRow):
    def __init__(self, title: str) -> None:
        super().__init__(selectable=False, activatable=False)
        lbl = Gtk.Label(label=_(title).upper(), xalign=0.0)
        lbl.add_css_class("androfus-section-title")
        self.set_child(lbl)


class AndrofusWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application) -> None:
        brand_name = get_app_name()
        super().__init__(application=app, title=brand_name, default_width=1200, default_height=800)

        self._rows_by_id: dict[str, _SidebarToolRow] = {}
        self._section_headers: list[tuple[_SidebarSectionHeader, str]] = []
        self._syncing_nav = False
        self.task_queue = TaskQueueManager(max_workers=3)

        self.split_view = Adw.NavigationSplitView(min_sidebar_width=250, max_sidebar_width=320)
        self.set_content(self.split_view)

        bp = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 780sp"))
        bp.add_setter(self.split_view, "collapsed", True)
        self.add_breakpoint(bp)

        # ---- Left Pane: Sidebar ----
        sidebar_toolbar = Adw.ToolbarView()
        sidebar_header = Adw.HeaderBar(show_end_title_buttons=False)
        self.brand_label = Gtk.Label(label=f"{brand_name} v{__version__}")
        self.brand_label.add_css_class("heading")
        sidebar_header.set_title_widget(self.brand_label)
        sidebar_toolbar.add_top_bar(sidebar_header)

        sidebar_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        sidebar_box.add_css_class("androfus-sidebar")

        self.search_entry = Gtk.SearchEntry(placeholder_text=_("Search USB module…"), margin_start=8, margin_end=8, margin_top=6)
        self.search_entry.connect("search-changed", self._on_search_changed)
        sidebar_box.append(self.search_entry)

        self.sidebar_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.sidebar_list.add_css_class("navigation-sidebar")
        self.sidebar_list.connect("row-selected", self._on_sidebar_row_selected)

        current_cat: str | None = None
        for entry in TOOL_REGISTRY:
            if entry.category != current_cat:
                current_cat = entry.category
                hdr = _SidebarSectionHeader(current_cat)
                self._section_headers.append((hdr, current_cat))
                self.sidebar_list.append(hdr)
            row = _SidebarToolRow(entry)
            self._rows_by_id[entry.page_id] = row
            self.sidebar_list.append(row)

        sidebar_scroll = Gtk.ScrolledWindow(vexpand=True)
        sidebar_scroll.set_child(self.sidebar_list)
        sidebar_box.append(sidebar_scroll)
        sidebar_toolbar.set_content(sidebar_box)
        self.sidebar_page = Adw.NavigationPage.new(sidebar_toolbar, brand_name)
        self.split_view.set_sidebar(self.sidebar_page)

        # ---- Right Pane: Main Workspace ----
        content_toolbar = Adw.ToolbarView()
        self.content_header = Adw.HeaderBar()

        self.page_title_widget = Adw.WindowTitle(
            title=_("Dashboard"),
            subtitle=_("{name} — USB Engineering Suite", name=brand_name),
        )
        self.content_header.set_title_widget(self.page_title_widget)

        menu = Gio.Menu()
        menu.append(_("Welcome Screen"), "app.welcome")
        menu.append(_("USB Self-Test & Reports"), "app.selftest")
        menu.append(_("Language & Branding / About"), "app.about")
        menu_btn = Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu)
        self.content_header.pack_end(menu_btn)

        content_toolbar.add_top_bar(self.content_header)

        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=140)

        get_win = lambda: self  # noqa: E731
        self.home_view = HomeDashboardView(self.navigate_to, self.task_queue)
        self.iso_view = IsoFlasherView(get_win)
        self.multiboot_view = MultiBootView(get_win)
        self.os_dl_view = OsDownloaderView(get_win)
        self.partitions_view = PartitionManagerView(get_win)
        self.format_view = FormatView(get_win)
        self.diagnostics_view = DiagnosticsView(get_win)
        self.benchmark_view = BenchmarkView(get_win)
        self.backup_view = BackupView(get_win)
        self.recovery_view = RecoveryView(get_win)
        self.usb_inspector_view = UsbInspectorMonitorView(get_win)
        self.security_view = SecurityNetView(get_win)
        self.advanced_storage_view = AdvancedStorageView(get_win)
        self.serial_dev_view = SerialDevView(get_win)
        self.management_view = ManagementView(get_win, self.task_queue, self._on_rename_app)

        views_map: dict[str, Gtk.Widget] = {
            "home": self.home_view,
            "iso": self.iso_view,
            "multiboot": self.multiboot_view,
            "os_dl": self.os_dl_view,
            "partitions": self.partitions_view,
            "format": self.format_view,
            "diagnostics": self.diagnostics_view,
            "benchmark": self.benchmark_view,
            "backup": self.backup_view,
            "recovery": self.recovery_view,
            "usb_inspector": self.usb_inspector_view,
            "security": self.security_view,
            "advanced_storage": self.advanced_storage_view,
            "serial_dev": self.serial_dev_view,
            "management": self.management_view,
        }
        for page_id, widget in views_map.items():
            self.stack.add_named(widget, page_id)

        content_toolbar.set_content(self.stack)
        self.content_page = Adw.NavigationPage.new(content_toolbar, _("Workspace"))
        self.split_view.set_content(self.content_page)

        self.navigate_to("home")
        self.connect("close-request", self._on_close)

        if not is_welcome_seen():
            GLib.idle_add(self._show_first_run_welcome)

    def _on_rename_app(self, new_name: str) -> None:
        self.set_title(new_name)
        self.brand_label.set_label(f"{new_name} v{__version__}")
        self.sidebar_page.set_title(new_name)
        self.home_view.update_brand_title(new_name)

    def navigate_to(self, page_id: str) -> None:
        if page_id not in self._rows_by_id:
            return
        self.stack.set_visible_child_name(page_id)
        row = self._rows_by_id[page_id]
        t_title = _(row.entry.title)
        t_sub = _(row.entry.subtitle)
        self.page_title_widget.set_title(t_title)
        self.page_title_widget.set_subtitle(t_sub)
        self.content_page.set_title(t_title)
        self._syncing_nav = True
        try:
            self.sidebar_list.select_row(row)
        finally:
            self._syncing_nav = False
        if self.split_view.get_collapsed():
            self.split_view.set_show_content(True)

    def _on_sidebar_row_selected(self, _box: Gtk.ListBox, row: Gtk.ListBoxRow | None) -> None:
        if self._syncing_nav or not isinstance(row, _SidebarToolRow):
            return
        self.navigate_to(row.entry.page_id)

    def _on_search_changed(self, entry: Gtk.SearchEntry) -> None:
        query = entry.get_text().strip().lower()
        visible_cats: set[str] = set()
        for _page_id, row in self._rows_by_id.items():
            hay = " ".join([
                row.entry.title,
                row.entry.subtitle,
                row.entry.category,
                row.entry.keywords,
                _(row.entry.title),
                _(row.entry.subtitle),
                _(row.entry.category),
            ]).lower()
            show = (not query) or (query in hay)
            row.set_visible(show)
            if show:
                visible_cats.add(row.entry.category)
        for hdr, cat in self._section_headers:
            hdr.set_visible(cat in visible_cats)

    def _show_first_run_welcome(self) -> bool:
        self.show_welcome_dialog()
        return False

    def show_welcome_dialog(self) -> None:
        """Present the sober workstation welcome dialog with quick navigation."""
        app_name = get_app_name()
        dlg_title = _("Welcome to {name}", name=app_name)
        use_adw_dialog = hasattr(Adw, "Dialog")
        if use_adw_dialog:
            dlg: Gtk.Widget = Adw.Dialog(title=dlg_title, content_width=560, content_height=560)
            close_fn = dlg.close
        else:
            dlg = Adw.Window(
                transient_for=self,
                modal=True,
                title=dlg_title,
                default_width=560,
                default_height=560,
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
        title_lbl = Gtk.Label(label=_("Welcome to {name} USB Suite", name=app_name), xalign=0.0, wrap=True)
        title_lbl.add_css_class("androfus-welcome-title")
        sub_lbl = Gtk.Label(
            label=_(
                "15-module Linux USB Engineering Suite: ISO/Multi-USB Flashing, GRUB2 & Ventoy MultiBoot, GParted-style Partitioner, 12-FS Format, SMART, Benchmarks, Cloning, Recovery, AndroVault Ultra, LUKS2, UART & DevTools."
            ),
            xalign=0.0,
            wrap=True,
        )
        sub_lbl.add_css_class("androfus-welcome-subtitle")
        tip_lbl = Gtk.Label(
            label=_("Tip: Run 'androfus --menu' for full-screen cfdisk-style terminal mode or 'androfus help' anytime."),
            xalign=0.0,
            wrap=True,
        )
        tip_lbl.add_css_class("dim-label")
        hero.append(title_lbl)
        hero.append(sub_lbl)
        hero.append(tip_lbl)
        box.append(hero)

        nav_group = Adw.PreferencesGroup(title=_("Quick Start — USB Modules"))
        quick_items = [
            ("iso", _("ISO / IMG / RAW Flasher"), _("Multi-USB, Windows 10/11, UEFI/BIOS, Secure Boot & persistence"), "media-optical-symbolic"),
            ("multiboot", _("MultiBoot Studio (GRUB2 & Ventoy)"), _("Multiple ISOs organized by category and per-distro persistence"), "drive-multidisk-symbolic"),
            ("partitions", _("Partition Manager"), _("GParted-style visual map, create, resize, UUID & GPT/MBR"), "view-list-symbolic"),
            ("security", _("USB Security, Vault Ultra & LUKS2"), _("Exclusive Androfus encryption, USBGuard, ClamAV, GPG & BadUSB"), "security-high-symbolic"),
        ]
        for page_id, row_title, row_sub, icon_name in quick_items:
            row = Adw.ActionRow(title=row_title, subtitle=row_sub, activatable=True)
            row.add_prefix(Gtk.Image.new_from_icon_name(icon_name))
            row.add_suffix(Gtk.Image.new_from_icon_name("go-next-symbolic"))

            def _on_row(_row: Adw.ActionRow, target: str = page_id) -> None:
                self.navigate_to(target)
                _dismiss()

            row.connect("activated", _on_row)
            nav_group.add(row)
        box.append(nav_group)

        safety = Gtk.Label(
            label=_("Protected by Polkit (pkexec): system disks hosting /, /boot, or /home are automatically blocked."),
            xalign=0.0,
            wrap=True,
        )
        safety.add_css_class("dim-label")
        box.append(safety)

        start_btn = Gtk.Button(label=_("Get Started"), halign=Gtk.Align.END)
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
        for view in (self.usb_inspector_view, self.security_view, self.serial_dev_view):
            try:
                view.cleanup()
            except Exception:  # noqa: BLE001
                pass
        self.task_queue.shutdown()
        return False


class AndrofusApp(Adw.Application):
    def __init__(self) -> None:
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        for name, cb in [
            ("welcome", self._on_welcome),
            ("selftest", self._on_selftest),
            ("about", self._on_about),
        ]:
            act = Gio.SimpleAction.new(name, None)
            act.connect("activate", cb)
            self.add_action(act)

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

    def _on_selftest(self, *_args) -> None:
        win = self.props.active_window
        if isinstance(win, AndrofusWindow):
            win.navigate_to("management")

    def _on_about(self, *_args) -> None:
        parent = self.props.active_window
        brand_name = get_app_name()
        if hasattr(Adw, "AboutDialog"):
            dlg = Adw.AboutDialog(
                application_name=brand_name,
                application_icon=APP_ID,
                developer_name="eloygumo",
                version=__version__,
                website=HOMEPAGE,
                issue_url=f"{HOMEPAGE}/issues",
                license_type=Gtk.License.GPL_3_0,
                comments=_(
                    "15-module Linux USB Engineering Suite: Multi-USB Flashing, MultiBoot (GRUB2/Ventoy), GParted Partitioning, 12-FS Format, SMART, Benchmarks, Cloning, Recovery, AndroVault Ultra, LUKS2, UART & DevTools."
                ),
            )
            dlg.present(parent)
        else:
            win = Adw.AboutWindow(
                transient_for=parent,
                application_name=brand_name,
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
