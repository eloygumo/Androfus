"""Tests for `androfus help`, `androfus welcome`, interactive `--menu`, and `debian/postinst`."""

from __future__ import annotations

import io
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from androfus.cli_ui import run_interactive_menu
from androfus.main import main as cli_main

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
POSTINST_PATH = os.path.join(REPO_ROOT, "debian", "postinst")


class CliAndWelcomeTestCase(unittest.TestCase):
    def test_help_variants_return_zero_and_include_sections(self) -> None:
        for argv in (["help"], ["--help"], ["-h"]):
            buf = io.StringIO()
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop("NO_COLOR", None)
                with redirect_stdout(buf):
                    rc = cli_main(argv)
            out = buf.getvalue()
            self.assertEqual(rc, 0, msg=f"Failed exit code for {argv}")
            self.assertIn("--menu", out)
            self.assertIn("androfus help", out)
            self.assertIn("https://github.com/eloygumo/Androfus", out)
            self.assertIn("COMMANDS", out)
            self.assertIn("AVAILABLE MODULES", out)
            self.assertIn("SAFETY & TIPS", out)

    def test_welcome_command_has_green_ansi_and_english_copy(self) -> None:
        buf = io.StringIO()
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("NO_COLOR", None)
            with redirect_stdout(buf):
                rc = cli_main(["welcome"])
        out = buf.getvalue()
        self.assertEqual(rc, 0)
        self.assertIn("\033[1;32m", out)
        self.assertIn("▄██████████████▄", out)
        self.assertIn("Welcome to Androfus for Linux!", out)
        self.assertIn("androfus --menu", out)
        self.assertIn("androfus help", out)

    def test_interactive_menu_flow(self) -> None:
        with tempfile.NamedTemporaryFile(suffix=".img", delete=False) as tf:
            tf.write(b"TEST_DISK_IMAGE" * 32)
            img_path = tf.name

        try:
            responses = iter([
                "2",        # Category 2: Disks & Forensics
                "1",        # Sub-option 1: List USB drives
                "1",        # Category 1: ISO & Boot Studio
                "7",        # Sub-option 7: Inspect ISO / IMG
                img_path,   # Path prompt
                "h",        # Show full help
                "z",        # Invalid option
                "0",        # Exit cleanly
            ])
            out_buf = io.StringIO()
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop("NO_COLOR", None)
                with patch("androfus.cli_ui.list_usb_disks", return_value=[]), patch(
                    "androfus.cli_ui.list_serial_ports", return_value=[]
                ):
                    rc = run_interactive_menu(
                        input_fn=lambda _prompt: next(responses),
                        output_stream=out_buf,
                    )
            out = out_buf.getvalue()
            self.assertEqual(rc, 0)
            self.assertIn("ANDROFUS INTERACTIVE MENU", out)
            self.assertIn("MAIN CATEGORIES", out)
            self.assertIn("No safe removable USB drives detected.", out)
            self.assertIn("Image Analysis:", out)
            self.assertIn("RAW_IMG", out)
            self.assertIn("COMMANDS", out)
            self.assertIn("Unknown option", out)
            self.assertIn("Goodbye from Androfus!", out)
        finally:
            os.remove(img_path)

    def test_postinst_syntax_and_green_welcome_output(self) -> None:
        syntax = subprocess.run(
            ["sh", "-n", POSTINST_PATH],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(syntax.returncode, 0, msg=syntax.stderr)

        run_cfg = subprocess.run(
            ["sh", POSTINST_PATH, "configure"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(run_cfg.returncode, 0, msg=run_cfg.stderr)
        self.assertIn("\x1b[1;32m", run_cfg.stdout)
        self.assertIn("▄██████████████▄", run_cfg.stdout)
        self.assertIn("Welcome to Androfus for Linux!", run_cfg.stdout)
        self.assertIn("androfus --menu", run_cfg.stdout)
        self.assertIn("androfus help", run_cfg.stdout)


if __name__ == "__main__":
    unittest.main()
