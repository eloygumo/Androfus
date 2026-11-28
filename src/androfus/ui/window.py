"""Main GTK4 + Libadwaita application window with NavigationSplitView & Dashboard."""

from __future__ import annotations

import json
import os

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from androfus import APP_ID, APP_NAME, HOMEPAGE, __version__  # noqa: E402
from androfus.ui.views.boot_extras_view import (  # noqa: E402
    MounterShrinkerView,
    OsDownloaderView,
    VmLabView,
)
from androfus.ui.views.disk_pro_view import (  # noqa: E402
    BenchmarkStressView,
    HexSectorView,
    PartitionManagerView,
    SecureWiperView,
)
from androfus.ui.views.disklab_view import DiskLabView  # noqa: E402
from androfus.ui.views.hardware_view import HardwareLabView  # noqa: E402
from androfus.ui.views.home_view import TOOL_REGISTRY, HomeDashboardView, ToolEntry  # noqa: E402
from androfus.ui.views.iso_view import IsoFlasherView  # noqa: E402
from androfus.ui.views.kernel_nfc_view import (  # noqa: E402
    NfcLabView,
    PowerTriageView,
    ScriptRunnerView,
    UsbKernelMonitorView,
)
from androfus.ui.views.multiboot_view import MultiBootView  # noqa: E402
from androfus.ui.views.security_net_view import (  # noqa: E402
    BadUsbGuardView,
    MalwareVaccineView,
    VaultView,
    WifiServerView,
)
from androfus.ui.views.storage_view import (  # noqa: E402
    BatchRenamerView,
    DuplicateFinderView,
    StorageAnalyzerView,
    UsbCleanerView,
)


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
        lbl = Gtk.Label(label=entry.title, xalign=0.0, hexpand=True)
        lbl.set_ellipsize(3)  # PANGO_ELLIPSIZE_END
        box.append(icon)
        box.append(lbl)
        self.set_child(box)


class _SidebarSectionHeader(Gtk.ListBoxRow):
    def __init__(self, title: str) -> None:
        super().__init__(selectable=False, activatable=False)
        lbl = Gtk.Label(label=title.upper(), xalign=0.0)
        lbl.add_css_class("androfus-section-title")
        self.set_child(lbl)


class AndrofusWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application) -> None:
        super().__init__(application=app, title=APP_NAME, default_width=1160, default_height=780)

        self._rows_by_id: dict[str, _SidebarToolRow] = {}
        self._section_headers: list[tuple[_SidebarSectionHeader, str]] = []
        self._syncing_nav = False

        # Responsive split view
        self.split_view = Adw.NavigationSplitView(min_sidebar_width=240, max_sidebar_width=310)
        self.set_content(self.split_view)

        bp = Adw.Breakpoint.new(Adw.BreakpointCondition.parse("max-width: 780sp"))
        bp.add_setter(self.split_view, "collapsed", True)
        self.add_breakpoint(bp)

        # ---- Left Pane: Sidebar ----
        sidebar_toolbar = Adw.ToolbarView()
        sidebar_header = Adw.HeaderBar(show_end_title_buttons=False)
        brand = Gtk.Label(label=f"Androfus v{__version__}")
        brand.add_css_class("heading")
        sidebar_header.set_title_widget(brand)
        sidebar_toolbar.add_top_bar(sidebar_header)

        sidebar_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        sidebar_box.add_css_class("androfus-sidebar")

        self.search_entry = Gtk.SearchEntry(placeholder_text="Buscar herramienta…", margin_start=8, margin_end=8, margin_top=6)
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
        self.split_view.set_sidebar(Adw.NavigationPage.new(sidebar_toolbar, APP_NAME))

        # ---- Right Pane: Main Workspace ----
        content_toolbar = Adw.ToolbarView()
        self.content_header = Adw.HeaderBar()

        self.page_title_widget = Adw.WindowTitle(title="Inicio / Dashboard", subtitle="Androfus Linux Suite")
        self.content_header.set_title_widget(self.page_title_widget)

        menu = Gio.Menu()
        menu.append("Welcome Screen", "app.welcome")
        menu.append("System Self-Test", "app.selftest")
        menu.append("Acerca de Androfus", "app.about")
        menu_btn = Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu)
        self.content_header.pack_end(menu_btn)

        content_toolbar.add_top_bar(self.content_header)

        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=140)

        # Instantiate all 23 views
        get_win = lambda: self  # noqa: E731
        self.home_view = HomeDashboardView(self.navigate_to)
        self.iso_view = IsoFlasherView(get_win)
        self.multiboot_view = MultiBootView(get_win)
        self.os_dl_view = OsDownloaderView(get_win)
        self.vm_view = VmLabView(get_win)
        self.mounter_view = MounterShrinkerView(get_win)

        self.disklab_view = DiskLabView(get_win)
        self.partitions_view = PartitionManagerView(get_win)
        self.sectors_view = HexSectorView(get_win)
        self.benchmark_view = BenchmarkStressView(get_win)
        self.wiper_view = SecureWiperView(get_win)

        self.analyzer_view = StorageAnalyzerView(get_win)
        self.dups_view = DuplicateFinderView(get_win)
        self.cleaner_view = UsbCleanerView(get_win)
        self.renamer_view = BatchRenamerView(get_win)

        self.vault_view = VaultView(get_win)
        self.vaccine_view = MalwareVaccineView(get_win)
        self.badusb_view = BadUsbGuardView(get_win)
        self.wifi_view = WifiServerView(get_win)

        self.hardware_view = HardwareLabView(get_win)
        self.kernel_view = UsbKernelMonitorView(get_win)
        self.triage_view = PowerTriageView(get_win)
        self.scripts_view = ScriptRunnerView(get_win)
        self.nfc_view = NfcLabView(get_win)

        views_map: dict[str, Gtk.Widget] = {
            "home": self.home_view,
            "iso": self.iso_view,
            "multiboot": self.multiboot_view,
            "os_dl": self.os_dl_view,
            "vm_box": self.vm_view,
            "mounter": self.mounter_view,
            "disklab": self.disklab_view,
            "partitions": self.partitions_view,
            "sectors": self.sectors_view,
            "benchmark": self.benchmark_view,
            "wiper": self.wiper_view,
            "analyzer": self.analyzer_view,
            "dups": self.dups_view,
            "cleaner": self.cleaner_view,
            "renamer": self.renamer_view,
            "vault": self.vault_view,
            "vaccine": self.vaccine_view,
            "badusb": self.badusb_view,
            "wifi": self.wifi_view,
            "hardware": self.hardware_view,
            "kernel": self.kernel_view,
            "triage": self.triage_view,
            "scripts": self.scripts_view,
            "nfc": self.nfc_view,
        }
        for page_id, widget in views_map.items():
            self.stack.add_named(widget, page_id)

        content_toolbar.set_content(self.stack)
        self.content_page = Adw.NavigationPage.new(content_toolbar, "Workspace")
        self.split_view.set_content(self.content_page)

        self.navigate_to("home")
        self.connect("close-request", self._on_close)

        if not is_welcome_seen():
            GLib.idle_add(self._show_first_run_welcome)

    def navigate_to(self, page_id: str) -> None:
        if page_id not in self._rows_by_id:
            return
        self.stack.set_visible_child_name(page_id)
        row = self._rows_by_id[page_id]
        self.page_title_widget.set_title(row.entry.title)
        self.page_title_widget.set_subtitle(row.entry.subtitle)
        self.content_page.set_title(row.entry.title)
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
        for page_id, row in self._rows_by_id.items():
            hay = f"{row.entry.title} {row.entry.subtitle} {row.entry.category} {row.entry.keywords}".lower()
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
        """Present the Obsidian Emerald welcome screen with quick-launch rows."""
        use_adw_dialog = hasattr(Adw, "Dialog")
        if use_adw_dialog:
            dlg: Gtk.Widget = Adw.Dialog(title=f"Welcome to {APP_NAME}", content_width=540, content_height=560)
            close_fn = dlg.close
        else:
            dlg = Adw.Window(
                transient_for=self,
                modal=True,
                title=f"Welcome to {APP_NAME}",
                default_width=540,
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
        title_lbl = Gtk.Label(label="Welcome to Androfus for Linux", xalign=0.0, wrap=True)
        title_lbl.add_css_class("androfus-welcome-title")
        sub_lbl = Gtk.Label(
            label="23-tool Open-source Bootable USB Creator, MultiBoot Studio, Forensic Disk Lab, Security & UART/ADB/NFC Toolkit.",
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

        nav_group = Adw.PreferencesGroup(title="Quick Start — Jump to a suite")
        quick_items = [
            ("iso", "ISO to USB Flasher", "Linux RAW DD & Windows 10/11 (Split WIM + Bypass)", "media-optical-symbolic"),
            ("multiboot", "Androy MultiBoot Studio", "GRUB2 UEFI + Legacy BIOS multi-ISO drive", "drive-multidisk-symbolic"),
            ("vault", "AndroVault AES-256 & Security", "AES-256-GCM Vault, Autorun Vaccine, BadUSB & Wi-Fi Share", "security-high-symbolic"),
            ("hardware", "Hardware, Kernel & NFC Lab", "UART Serial, ADB/Fastboot, APK Extractor, dmesg & NDEF", "utilities-terminal-symbolic"),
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
        for view in (self.hardware_view, self.vm_view, self.badusb_view, self.wifi_view, self.kernel_view):
            try:
                view.cleanup()
            except Exception:  # noqa: BLE001
                pass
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
            win.navigate_to("triage")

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
                comments="Full Linux suite: Bootable USB, Androy MultiBoot, Forensic Disk Lab, Security Vault & UART/ADB/NFC.",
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
