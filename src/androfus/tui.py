"""Full-screen `cfdisk`-style sober workstation terminal UI (curses) for all 15 USB modules."""

from __future__ import annotations

import curses
import io
import re
import sys
import textwrap
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass, field
from typing import Any

from androfus import HOMEPAGE, __version__
from androfus.cli_ui import USB_LOGO_LINES, _TerminalMenu
from androfus.core.config import get_app_name
from androfus.core.disks import list_usb_disks
from androfus.core.i18n import tr as _
from androfus.core.kernel_lab import list_usb_descriptors
from androfus.core.serial_lab import list_serial_ports

ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def strip_ansi(text: str) -> str:
    """Remove ANSI CSI color escape sequences for clean curses rendering."""
    return ANSI_RE.sub("", text)


@dataclass(frozen=True)
class TuiTool:
    category_id: str
    tool_key: str
    title: str
    description: str
    inline: bool = False


@dataclass(frozen=True)
class TuiCategory:
    id: str
    key: str
    title: str
    tools: tuple[TuiTool, ...]


TUI_CATEGORIES: tuple[TuiCategory, ...] = (
    TuiCategory(
        id="boot",
        key="1",
        title="Flashing & MultiBoot",
        tools=(
            TuiTool("boot", "1", "ISO/IMG/RAW + Multi-USB Flasher", "ISO/IMG/RAW with auto-decompression (.gz/.xz/.zst/.zip), Multi-USB, SHA-256 verify & persistence.", False),
            TuiTool("boot", "2", "Windows 10/11 USB Installer", "GPT/MBR layout, automatic Split WIM (>4 GiB) & Win11 TPM/RAM/Secure Boot bypass.", False),
            TuiTool("boot", "3", "MultiBoot (GRUB2 & Ventoy)", "Import/delete ISOs by category, update bootloader, validate images & per-distro persistence.", False),
            TuiTool("boot", "4", "Official Linux ISO Downloader", "Download official ISOs: Debian, Ubuntu, Mint, Fedora, Arch, Kali, Tails, Clonezilla.", False),
            TuiTool("boot", "5", "ISO / IMG Image Inspector", "Detect OS family, UEFI/BIOS/Secure Boot support, WIM >4 GiB & recommended mode.", False),
        ),
    ),
    TuiCategory(
        id="disks",
        key="2",
        title="Partitions & Format",
        tools=(
            TuiTool("disks", "1", "List Safe USB Drives", "List only removable USB/MMC drives while hiding internal OS/system disks.", True),
            TuiTool("disks", "2", "USB Formatter (12 FS)", "FAT16, FAT32, exFAT, NTFS, EXT2/3/4, Btrfs, XFS, F2FS, UDF, Swap, cluster size & wipe.", False),
            TuiTool("disks", "3", "Secure Erase (Wipe / TRIM)", "Zero-fill, CSPRNG random, DoD 3-pass, hardware TRIM & free-space shredder.", False),
            TuiTool("disks", "4", "Partition Manager", "GParted style: layout map, GPT/MBR tables, create, resize, label, UUID & flags.", False),
            TuiTool("disks", "5", "Convert GPT/MBR & Copy Part", "Safe GPT <-> MBR table conversion and block-by-block partition copy.", False),
        ),
    ),
    TuiCategory(
        id="diag",
        key="3",
        title="Diagnostics & Cloning",
        tools=(
            TuiTool("diag", "1", "SMART & I/O Health Check", "SMART attributes, temperature, kernel I/O errors, stability jitter & auto-diagnosis.", False),
            TuiTool("diag", "2", "Bad Sectors & Fake USB Test", "Non-destructive bad-sector read scan & counterfeit capacity wrap-around test.", False),
            TuiTool("diag", "3", "Benchmarks (KDiskMark Style)", "Sequential read/write, random 4K IOPS, latency, history & device comparison.", False),
            TuiTool("diag", "4", "Clone, Rescue .map & Rsync", "USB-to-USB, 1:1 image, error-tolerant resumable rescue clone & incremental rsync.", False),
            TuiTool("diag", "5", "Backup / Restore PTable", "Backup and restore GPT/MBR partition tables using sfdisk.", False),
            TuiTool("diag", "6", "Recovery & Repair Lab", "Signature file carving, lost partition scan, FS/GPT/MBR repair & recovery reports.", False),
        ),
    ),
    TuiCategory(
        id="security",
        key="4",
        title="Inspector, Vault & Sec",
        tools=(
            TuiTool("security", "1", "USB Inspector & Hub Tree", "VID:PID, vendor, serial, USB version, Mbps, bMaxPower, kernel driver & USB tree.", True),
            TuiTool("security", "2", "Kernel Monitor & R/W Stats", "Kernel USB connect/disconnect events (dmesg) and live block read/write stats.", True),
            TuiTool("security", "3", "AndroVault Ultra (.avlt)", "Exclusive Androfus encryption (Scrypt+PBKDF2+ChaCha20+AES-GCM) unreadable on Win/Android.", False),
            TuiTool("security", "4", "LUKS2 Encrypted Volumes", "Format, unlock, and lock encrypted USB partitions with LUKS2 Argon2id.", False),
            TuiTool("security", "5", "Policy, USBGuard, ClamAV, GPG", "Authorized/blocked VID:PID lists, USBGuard rules, ClamAV scan & GPG verification.", False),
            TuiTool("security", "6", "Vaccine, BadUSB, RO & Wi-Fi", "autorun.inf vaccine, heuristic scan, BadUSB HID guard, Read-Only mount & LAN HTTP.", False),
        ),
    ),
    TuiCategory(
        id="storage",
        key="5",
        title="Advanced Storage Tools",
        tools=(
            TuiTool("storage", "1", "Hex LBA & Binary Comparator", "Hexadecimal LBA sector/metadata viewer and byte-by-byte binary image comparator.", False),
            TuiTool("storage", "2", "MD5 / SHA-256 / SHA-512 Hashes", "Cryptographic integrity hash generator and verifier for files and images.", False),
            TuiTool("storage", "3", "Image Shrinker / Compressor", "Compress .img/.iso as zstd, xz, gzip or trim trailing zero padding.", False),
            TuiTool("storage", "4", "Space Analyzer & Duplicates", "Category breakdown, largest folders/files & exact SHA-256 duplicate finder.", False),
            TuiTool("storage", "5", "USB Junk & Batch Renamer", "Clean .DS_Store/Thumbs.db/$RECYCLE.BIN and apply collision-safe batch renames.", False),
        ),
    ),
    TuiCategory(
        id="devmgmt",
        key="6",
        title="UART, DevTools & Mgmt",
        tools=(
            TuiTool("devmgmt", "1", "USB Serial UART Ports", "Detect CH340, CP210x, FTDI, and PL2303 USB-to-Serial adapters.", True),
            TuiTool("devmgmt", "2", "ADB, Fastboot, APK, MTP & udev", "Manage authorized devices, extract APKs, inspect MTP mounts & generate udev rules.", False),
            TuiTool("devmgmt", "3", "Export 1-Click Report", "Generate full USB, hardware, policy & Self-Test report in PDF, JSON, CSV, or TXT.", False),
            TuiTool("devmgmt", "4", "System Self-Test & Audit", "Verify USB/parted/wimtools/smartctl/cryptsetup/adb tool availability.", True),
            TuiTool("devmgmt", "5", "Safe Bash Script Runner", "Execute built-in USB maintenance presets or custom bash commands as user.", False),
            TuiTool("devmgmt", "6", "Rename Application / Branding", "Customize suite title displayed across GUI, TUI, and exported reports.", False),
            TuiTool("devmgmt", "7", "Interface Language (Auto/EN/ES)", "Switch between Automatic (System — English default), English, or Spanish.", False),
        ),
    ),
)


@dataclass
class TuiState:
    focus: str = "tools"  # "categories" | "tools" | "output"
    cat_idx: int = 0
    tool_idx: int = 0
    tool_scroll: int = 0
    output_scroll: int = 0
    usb_count: int = 0
    bus_usb_count: int = 0
    uart_count: int = 0
    output_title: str = ""
    output_lines: list[str] = field(default_factory=list)
    status_msg: str = ""
    show_help_overlay: bool = False
    should_exit: bool = False
    launch_gui: bool = False

    def __post_init__(self) -> None:
        if not self.output_title:
            self.output_title = _("WORKSPACE OUTPUT")
        if not self.status_msg:
            self.status_msg = _("Ready — Protected by Polkit (pkexec).")
        if not self.output_lines:
            self.output_lines = [
                _("Welcome to {name} — USB Engineering Suite!", name=get_app_name()),
                _("Navigate categories (1-6 or ↑/↓), press Tab/←/→ to switch panes, and Enter to execute."),
                "",
                _("• 15 USB Engineering Modules: Multi-USB Flash, MultiBoot (GRUB2/Ventoy), GParted-style Partitioner,"),
                _("  12-FS Format, SMART, KDiskMark Benchmarks, Cloning, Recovery, AndroVault Ultra, LUKS2, UART & Reports."),
                _("• Customize app branding or language anytime in Category 6 (--set-name / --lang)."),
                f"• GitHub: {HOMEPAGE}",
            ]

    @property
    def active_category(self) -> TuiCategory:
        return TUI_CATEGORIES[self.cat_idx]

    @property
    def active_tool(self) -> TuiTool:
        tools = self.active_category.tools
        idx = max(0, min(self.tool_idx, len(tools) - 1))
        return tools[idx]


def refresh_hardware_counts(state: TuiState) -> None:
    """Safely refresh live removable USB, sysfs bus, and serial UART counts."""
    try:
        state.usb_count = len(list_usb_disks())
    except Exception:  # noqa: BLE001
        state.usb_count = 0
    try:
        state.bus_usb_count = len(list_usb_descriptors())
    except Exception:  # noqa: BLE001
        state.bus_usb_count = 0
    try:
        state.uart_count = len(list_serial_ports())
    except Exception:  # noqa: BLE001
        state.uart_count = 0


def run_inline_tool(state: TuiState, tool: TuiTool) -> None:
    """Execute an instant/non-interactive tool and capture clean text into `state.output_lines`."""
    buf = io.StringIO()
    err_buf = io.StringIO()
    menu = _TerminalMenu(input_fn=lambda _p: "", output=buf)
    try:
        with redirect_stdout(buf), redirect_stderr(err_buf):
            menu.run_tool(tool.category_id, tool.tool_key)
    except Exception as exc:  # noqa: BLE001
        buf.write(f"\n[ERROR] {exc}\n")

    combined = strip_ansi(buf.getvalue())
    err_txt = strip_ansi(err_buf.getvalue()).strip()
    if err_txt:
        combined = f"{combined.rstrip()}\n[STDERR]\n{err_txt}" if combined.strip() else err_txt

    lines = [ln.rstrip() for ln in combined.splitlines()]
    t_title = _(tool.title)
    state.output_title = _("OUTPUT — {title}", title=t_title)
    state.output_lines = lines or [_("(no output)")]
    state.output_scroll = 0
    state.status_msg = _("Completed: {title} ({cnt} lines)", title=t_title, cnt=len(state.output_lines))


def _safe_addstr(win: Any, y: int, x: int, text: str, attr: int = 0) -> None:
    """Bounds-checked curses addstr that never fails on resize or bottom-right cell."""
    if not text:
        return
    h, w = win.getmaxyx()
    if y < 0 or y >= h or x < 0 or x >= w:
        return
    max_len = (w - x - 1) if y == h - 1 else (w - x)
    if max_len <= 0:
        return
    try:
        win.addstr(y, x, text[:max_len], attr)
    except curses.error:
        pass


def _draw_box(
    win: Any,
    y: int,
    x: int,
    h: int,
    w: int,
    title: str,
    border_attr: int,
    title_attr: int,
) -> None:
    if h < 3 or w < 6:
        return
    inner_w = w - 2
    _safe_addstr(win, y, x, "┌" + ("─" * inner_w) + "┐", border_attr)
    if title:
        label = f" {title[:max(0, inner_w - 2)]} "
        _safe_addstr(win, y, x + 2, label, title_attr)
    for row in range(y + 1, y + h - 1):
        _safe_addstr(win, row, x, "│", border_attr)
        _safe_addstr(win, row, x + w - 1, "│", border_attr)
    _safe_addstr(win, y + h - 1, x, "└" + ("─" * inner_w) + "┘", border_attr)


def _init_colors() -> dict[str, int]:
    """Sober cfdisk-style color pairs: neutral slate/white framing + restrained emerald accent."""
    attrs = {
        "accent": curses.A_BOLD,
        "border": curses.A_DIM,
        "border_focus": curses.A_BOLD,
        "highlight": curses.A_REVERSE | curses.A_BOLD,
        "bar": curses.A_REVERSE | curses.A_BOLD,
        "text": curses.A_NORMAL,
        "dim": curses.A_DIM,
        "muted_badge": curses.A_BOLD,
        "warn": curses.A_BOLD,
        "green": curses.A_BOLD,
    }
    try:
        if curses.has_colors():
            curses.start_color()
            curses.use_default_colors()
            curses.init_pair(1, curses.COLOR_GREEN, -1)
            curses.init_pair(2, curses.COLOR_BLACK, curses.COLOR_WHITE)
            curses.init_pair(3, curses.COLOR_WHITE, -1)
            curses.init_pair(4, curses.COLOR_BLACK, curses.COLOR_GREEN)
            curses.init_pair(5, curses.COLOR_YELLOW, -1)
            attrs = {
                "accent": curses.color_pair(1) | curses.A_BOLD,
                "green": curses.color_pair(1) | curses.A_BOLD,
                "border": curses.color_pair(3) | curses.A_DIM,
                "border_focus": curses.color_pair(3) | curses.A_BOLD,
                "highlight": curses.color_pair(4) | curses.A_BOLD,
                "bar": curses.color_pair(2),
                "text": curses.color_pair(3),
                "dim": curses.color_pair(3) | curses.A_DIM,
                "muted_badge": curses.color_pair(3) | curses.A_BOLD,
                "warn": curses.color_pair(5),
            }
    except curses.error:
        pass
    return attrs


def _ensure_tool_scroll(state: TuiState, visible_rows: int) -> None:
    if visible_rows <= 0:
        state.tool_scroll = 0
        return
    if state.tool_idx < state.tool_scroll:
        state.tool_scroll = state.tool_idx
    elif state.tool_idx >= state.tool_scroll + visible_rows:
        state.tool_scroll = state.tool_idx - visible_rows + 1


def _render_help_overlay(win: Any, h: int, w: int, attrs: dict[str, int]) -> None:
    box_w = min(w - 4, 68)
    box_h = min(h - 4, 17)
    if box_w < 30 or box_h < 10:
        return
    oy = (h - box_h) // 2
    ox = (w - box_w) // 2
    for row in range(oy, oy + box_h):
        _safe_addstr(win, row, ox, " " * box_w, attrs["text"])
    _draw_box(win, oy, ox, box_h, box_w, _("{name} — SHORTCUTS", name=get_app_name().upper()), attrs["border_focus"], attrs["accent"])
    help_lines = [
        _("↑ / ↓  (or k / j)  : Move selection in active pane / scroll output"),
        _("Tab / ← / →        : Switch focus (Categories -> Tools -> Output)"),
        _("1 - 6              : Jump directly to category 1..6"),
        _("Enter              : Open category / Run selected tool"),
        _("PgUp / PgDn        : Scroll live output pane anytime"),
        _("r                  : Refresh USB & UART hardware counters"),
        _("g                  : Switch to GTK4 / Libadwaita Desktop GUI"),
        _("h  (or ?)          : Toggle this help overlay"),
        _("q  (or Esc)        : Quit TUI"),
        "",
        _("CLI flags: androfus help | --lang auto|en|es | --report out.pdf"),
        _("Press any key to close this help window..."),
    ]
    for i, line in enumerate(help_lines[: box_h - 3]):
        _safe_addstr(win, oy + 2 + i, ox + 2, line[: box_w - 4], attrs["text"] if i < 9 else attrs["accent"])


def render_tui(win: Any, state: TuiState, attrs: dict[str, int]) -> None:
    """Render the full-screen cfdisk-style sober Graphite & Emerald TUI."""
    win.erase()
    h, w = win.getmaxyx()

    if h < 16 or w < 56:
        msg = _("Terminal too small (need >= 56x16). Resize or press 'q' to quit.")
        _safe_addstr(win, max(0, h // 2), max(0, (w - len(msg)) // 2), msg, attrs["warn"])
        win.refresh()
        return

    app_title = get_app_name().upper()
    left_hdr = f" {app_title} v{__version__}  —  " + _("USB Engineering Suite")
    right_hdr = f"[USBs: {state.usb_count}]  [Bus: {state.bus_usb_count}]  [UART: {state.uart_count}] "
    gap = max(1, w - len(left_hdr) - len(right_hdr))
    top_bar = (left_hdr + (" " * gap) + right_hdr)[:w]
    _safe_addstr(win, 0, 0, top_bar.ljust(w), attrs["bar"])

    body_y = 1
    body_h = h - 2
    left_w = max(30, min(42, w * 36 // 100))
    right_x = left_w
    right_w = w - left_w

    cat_h = min(9, max(8, body_h // 3))
    cat_title = _("CATEGORIES [1-6]") + (" *" if state.focus == "categories" else "")
    _draw_box(
        win,
        body_y,
        0,
        cat_h,
        left_w,
        cat_title,
        attrs["border_focus"] if state.focus == "categories" else attrs["border"],
        attrs["accent"] if state.focus == "categories" else attrs["muted_badge"],
    )
    for idx, cat in enumerate(TUI_CATEGORIES):
        if idx >= cat_h - 2:
            break
        is_sel = idx == state.cat_idx
        marker = "▸" if is_sel else " "
        cnt = f"({len(cat.tools)})"
        inner_w = left_w - 2
        left_txt = f"{marker} {cat.key}. {_(cat.title)}"
        pad = max(1, inner_w - len(left_txt) - len(cnt) - 1)
        row_str = f"{left_txt}{' ' * pad}{cnt} "[:inner_w].ljust(inner_w)
        if is_sel and state.focus == "categories":
            attr = attrs["highlight"]
        elif is_sel:
            attr = attrs["accent"]
        else:
            attr = attrs["text"]
        _safe_addstr(win, body_y + 1 + idx, 1, row_str, attr)

    tools_y = body_y + cat_h
    tools_h = body_h - cat_h
    active_cat_title = _(state.active_category.title).upper()
    tools_title = active_cat_title + (" *" if state.focus == "tools" else "")
    _draw_box(
        win,
        tools_y,
        0,
        tools_h,
        left_w,
        tools_title,
        attrs["border_focus"] if state.focus == "tools" else attrs["border"],
        attrs["accent"] if state.focus == "tools" else attrs["muted_badge"],
    )
    tools = state.active_category.tools
    tool_rows = max(1, tools_h - 2)
    _ensure_tool_scroll(state, tool_rows)
    inner_w = left_w - 2
    for row_offset in range(tool_rows):
        t_idx = state.tool_scroll + row_offset
        if t_idx >= len(tools):
            break
        tool = tools[t_idx]
        is_sel = t_idx == state.tool_idx
        marker = "▸" if is_sel else " "
        badge = "•" if tool.inline else "›"
        txt = f"{marker} {badge} {_(tool.title)}"[:inner_w].ljust(inner_w)
        if is_sel and state.focus == "tools":
            attr = attrs["highlight"]
        elif is_sel:
            attr = attrs["accent"]
        else:
            attr = attrs["text"]
        _safe_addstr(win, tools_y + 1 + row_offset, 1, txt, attr)

    ws_title = _("{cat} — WORKSPACE", cat=active_cat_title) + (" *" if state.focus == "output" else "")
    _draw_box(
        win,
        body_y,
        right_x,
        body_h,
        right_w,
        ws_title,
        attrs["border_focus"] if state.focus == "output" else attrs["border"],
        attrs["accent"] if state.focus == "output" else attrs["muted_badge"],
    )
    r_inner = right_w - 2
    tool = state.active_tool
    tool_title_tr = _(tool.title)
    tool_desc_tr = _(tool.description)
    show_logo = right_w >= 56 and h >= 24

    if show_logo:
        detail_h = 12
        logo_w = len(USB_LOGO_LINES[0])
        desc_x = right_x + 2 + logo_w + 3
        desc_w = max(12, right_x + right_w - 2 - desc_x)
        for i, l_line in enumerate(USB_LOGO_LINES):
            _safe_addstr(win, body_y + 1 + i, right_x + 2, l_line, attrs["green"])

        _safe_addstr(win, body_y + 1, desc_x, tool_title_tr[:desc_w], attrs["accent"])
        mode_txt = _("[Instant Output — runs inline]") if tool.inline else _("[Interactive / Polkit — press Enter]")
        mode_attr = attrs["dim"] if tool.inline else attrs["warn"]
        _safe_addstr(win, body_y + 2, desc_x, mode_txt[:desc_w], mode_attr)

        wrapped = textwrap.wrap(tool_desc_tr, width=desc_w) or [""]
        for wi, wline in enumerate(wrapped[:4]):
            _safe_addstr(win, body_y + 4 + wi, desc_x, wline, attrs["text"])

        _safe_addstr(win, body_y + 9, desc_x, _("Status: {msg}", msg=state.status_msg)[:desc_w], attrs["dim"])
        _safe_addstr(win, body_y + 11, desc_x, _("Polkit Guard: OS & internal NVMe/SATA blocked.")[:desc_w], attrs["dim"])
    else:
        detail_h = 5
        _safe_addstr(win, body_y + 1, right_x + 2, tool_title_tr[: r_inner - 2], attrs["accent"])
        mode_txt = _("[Instant]") if tool.inline else _("[Interactive/Polkit]")
        _safe_addstr(win, body_y + 2, right_x + 2, mode_txt[: r_inner - 2], attrs["dim"])
        wrapped = textwrap.wrap(tool_desc_tr, width=max(10, r_inner - 2)) or [""]
        for wi, wline in enumerate(wrapped[:2]):
            _safe_addstr(win, body_y + 3 + wi, right_x + 2, wline, attrs["text"])

    div_y = body_y + 1 + detail_h
    if div_y < body_y + body_h - 3:
        _safe_addstr(win, div_y, right_x, "├" + ("─" * r_inner) + "┤", attrs["border"])
        out_hdr = f" {state.output_title} "
        scroll_hint = "[PgUp/PgDn]"
        _safe_addstr(win, div_y, right_x + 2, out_hdr[: max(0, r_inner - 14)], attrs["muted_badge"])
        if r_inner > len(scroll_hint) + 4:
            _safe_addstr(win, div_y, right_x + right_w - len(scroll_hint) - 2, scroll_hint, attrs["dim"])

        out_y = div_y + 1
        out_rows = max(1, (body_y + body_h - 1) - out_y)
        wrap_w = max(12, r_inner - 2)
        wrapped_out: list[str] = []
        for raw_line in state.output_lines:
            if not raw_line:
                wrapped_out.append("")
            else:
                wrapped_out.extend(textwrap.wrap(raw_line, width=wrap_w, replace_whitespace=False) or [""])
        max_scroll = max(0, len(wrapped_out) - out_rows)
        state.output_scroll = max(0, min(state.output_scroll, max_scroll))
        for i in range(out_rows):
            line_idx = state.output_scroll + i
            if line_idx >= len(wrapped_out):
                break
            _safe_addstr(win, out_y + i, right_x + 2, wrapped_out[line_idx][:wrap_w], attrs["text"])

    cmd_full = _(" [↑/↓] Move  [Tab/←/→] Pane  [Enter] Run  [1-6] Cat  [PgUp/Dn] Scroll  [r] Ref  [h] Help  [g] GUI  [q] Quit ")
    cmd_compact = _(" [↑/↓] Move  [Tab] Pane  [Enter] Run  [1-6] Cat  [h] Help  [g] GUI  [q] Quit ")
    cmd_bar = cmd_full if w >= len(cmd_full) + 1 else cmd_compact
    _safe_addstr(win, h - 1, 0, cmd_bar[: max(0, w - 1)].ljust(max(0, w - 1)), attrs["bar"])

    if state.show_help_overlay:
        _render_help_overlay(win, h, w, attrs)

    win.refresh()


def handle_key(state: TuiState, ch: int) -> str | None:
    """Process one key press; return `'run_tool'` when Enter invokes a tool, else None."""
    if state.show_help_overlay:
        state.show_help_overlay = False
        return None

    if ch in (ord("q"), ord("Q"), 27):
        state.should_exit = True
        return None

    if ch in (ord("g"), ord("G")):
        state.launch_gui = True
        state.should_exit = True
        return None

    if ch in (ord("h"), ord("H"), ord("?")):
        state.show_help_overlay = True
        return None

    if ch in (ord("r"), ord("R")):
        refresh_hardware_counts(state)
        state.status_msg = _("Refreshed: {u} USB(s), {s} UART(s).", u=state.usb_count, s=state.uart_count)
        return None

    if ord("1") <= ch <= ord("6"):
        idx = ch - ord("1")
        if idx < len(TUI_CATEGORIES):
            state.cat_idx = idx
            state.tool_idx = 0
            state.tool_scroll = 0
            state.focus = "tools"
            state.status_msg = _("Category: {cat}", cat=_(state.active_category.title))
        return None

    panes = ("categories", "tools", "output")
    if ch == 9:
        state.focus = panes[(panes.index(state.focus) + 1) % len(panes)]
        return None
    if ch == curses.KEY_RIGHT:
        state.focus = panes[min(len(panes) - 1, panes.index(state.focus) + 1)]
        return None
    if ch == curses.KEY_LEFT:
        state.focus = panes[max(0, panes.index(state.focus) - 1)]
        return None

    if ch == curses.KEY_NPAGE:
        state.output_scroll = min(max(0, len(state.output_lines) - 1), state.output_scroll + 8)
        return None
    if ch == curses.KEY_PPAGE:
        state.output_scroll = max(0, state.output_scroll - 8)
        return None

    if ch in (curses.KEY_UP, ord("k"), ord("K")):
        if state.focus == "categories":
            if state.cat_idx > 0:
                state.cat_idx -= 1
                state.tool_idx = 0
                state.tool_scroll = 0
        elif state.focus == "tools":
            if state.tool_idx > 0:
                state.tool_idx -= 1
        else:
            state.output_scroll = max(0, state.output_scroll - 1)
        return None

    if ch in (curses.KEY_DOWN, ord("j"), ord("J")):
        if state.focus == "categories":
            if state.cat_idx < len(TUI_CATEGORIES) - 1:
                state.cat_idx += 1
                state.tool_idx = 0
                state.tool_scroll = 0
        elif state.focus == "tools":
            if state.tool_idx < len(state.active_category.tools) - 1:
                state.tool_idx += 1
        else:
            state.output_scroll = min(max(0, len(state.output_lines) - 1), state.output_scroll + 1)
        return None

    if ch in (10, 13, curses.KEY_ENTER):
        if state.focus == "categories":
            state.focus = "tools"
            return None
        if state.focus == "tools":
            return "run_tool"
    return None


def _run_external_tool_suspended(stdscr: Any, state: TuiState, tool: TuiTool) -> None:
    """Temporarily leave curses to run an interactive / Polkit tool, then return cleanly."""
    curses.endwin()
    t_title = _(tool.title)
    t_desc = _(tool.description)
    print(f"\n\033[1;32m══ {get_app_name()} :: {t_title} ══════════════════════════════\033[0m")
    print(f"\033[2;37m{t_desc}\033[0m\n")
    menu = _TerminalMenu(input_fn=input, output=sys.stdout)
    try:
        menu.run_tool(tool.category_id, tool.tool_key)
        state.status_msg = _("Finished: {title}", title=t_title)
    except (KeyboardInterrupt, EOFError):
        print("\n" + _("Cancelled."))
        state.status_msg = _("Cancelled: {title}", title=t_title)
    except Exception as exc:  # noqa: BLE001
        print(f"\n\033[1;31m[ERROR] {exc}\033[0m")
        state.status_msg = _("Error in {title}: {err}", title=t_title, err=exc)

    try:
        input("\n\033[1;32m" + _("Press Enter to return to TUI...") + "\033[0m")
    except (KeyboardInterrupt, EOFError):
        pass

    refresh_hardware_counts(state)
    stdscr.clear()
    stdscr.refresh()


def _curses_main(stdscr: Any) -> TuiState:
    try:
        curses.curs_set(0)
    except curses.error:
        pass
    stdscr.keypad(True)
    attrs = _init_colors()
    state = TuiState()
    refresh_hardware_counts(state)

    while not state.should_exit:
        render_tui(stdscr, state, attrs)
        ch = stdscr.getch()
        if ch == curses.KEY_RESIZE:
            continue
        action = handle_key(state, ch)
        if action == "run_tool":
            tool = state.active_tool
            if tool.inline:
                run_inline_tool(state, tool)
            else:
                _run_external_tool_suspended(stdscr, state, tool)
    return state


def run_fullscreen_tui() -> int:
    """Launch the full-screen `cfdisk`-style sober workstation TUI."""
    state = curses.wrapper(_curses_main)
    if state.launch_gui:
        from androfus.ui.window import run_gui

        return run_gui(["androfus"])
    return 0
