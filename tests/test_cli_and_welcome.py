"""Tests for `androfus help`, `androfus welcome`, interactive `--menu`, CLI flags, and `debian/postinst`."""

from __future__ import annotations

import io
import json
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
        with tempfile.TemporaryDirectory() as cfg_tmp:
            for argv in (["help"], ["--help"], ["-h"]):
                buf = io.StringIO()
                with patch.dict(os.environ, {"XDG_CONFIG_HOME": cfg_tmp, "ANDROFUS_LANG": "en"}, clear=False):
                    os.environ.pop("NO_COLOR", None)
                    with redirect_stdout(buf):
                        rc = cli_main(argv)
                out = buf.getvalue()
                self.assertEqual(rc, 0, msg=f"Failed exit code for {argv}")
                self.assertIn("--menu", out)
                self.assertIn("--report", out)
                self.assertIn("--compare", out)
                self.assertIn("--set-name", out)
                self.assertIn("--lang", out)
                self.assertIn("androfus help", out)
                self.assertIn("https://github.com/eloygumo/Androfus", out)
                self.assertIn("CLI & INTERACTIVE COMMANDS", out)
                self.assertIn("15 USB ENGINEERING MODULES", out)
                self.assertIn("SAFETY & SYSTEM PROTECTION", out)
                self.assertNotIn("QEMU", out)
                self.assertNotIn("NFC", out)

    def test_welcome_command_has_green_ansi_and_english_copy(self) -> None:
        with tempfile.TemporaryDirectory() as cfg_tmp:
            buf = io.StringIO()
            with patch.dict(os.environ, {"XDG_CONFIG_HOME": cfg_tmp, "ANDROFUS_LANG": "en"}, clear=False):
                os.environ.pop("NO_COLOR", None)
                with redirect_stdout(buf):
                    rc = cli_main(["welcome"])
            out = buf.getvalue()
            self.assertEqual(rc, 0)
            self.assertIn("\033[1;32m", out)
            self.assertIn("▄██████████████▄", out)
            self.assertIn("Welcome to Androfus — USB Engineering Suite!", out)
            self.assertIn("androfus --menu", out)
            self.assertIn("androfus help", out)

    def test_interactive_menu_flow(self) -> None:
        with tempfile.TemporaryDirectory() as cfg_tmp, tempfile.NamedTemporaryFile(suffix=".img", delete=False) as tf:
            tf.write(b"TEST_DISK_IMAGE" * 32)
            img_path = tf.name

            try:
                responses = iter([
                    "2",        # Category 2: Particiones & Formateo
                    "1",        # Sub-option 1: List safe removable USB drives
                    "1",        # Category 1: Grabación USB & MultiBoot
                    "5",        # Sub-option 5: Inspect ISO/IMG
                    img_path,   # Path prompt
                    "h",        # Show full help
                    "z",        # Invalid option
                    "0",        # Exit cleanly
                ])
                out_buf = io.StringIO()
                with patch.dict(os.environ, {"XDG_CONFIG_HOME": cfg_tmp, "ANDROFUS_LANG": "en"}, clear=False):
                    os.environ.pop("NO_COLOR", None)
                    with patch("androfus.cli_ui.list_usb_disks", return_value=[]), patch(
                        "androfus.cli_ui.list_serial_ports", return_value=[]
                    ):
                        rc = run_interactive_menu(
                            input_fn=lambda _prompt: next(responses),
                            output=out_buf,
                        )
                out = out_buf.getvalue()
                self.assertEqual(rc, 0)
                self.assertIn("ANDROFUS TERMINAL MENU", out)
                self.assertIn("MAIN CATEGORIES", out)
                self.assertIn("No safe removable USB drives detected.", out)
                self.assertIn("raw_img", out)
                self.assertIn("CLI & INTERACTIVE COMMANDS", out)
                self.assertIn("Unknown option", out)
                self.assertIn("Goodbye from Androfus!", out)
            finally:
                os.remove(img_path)

    def test_cli_set_name_compare_report_selftest_and_vault(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_home = os.path.join(tmp, "cfg")
            f1 = os.path.join(tmp, "a.bin")
            f2 = os.path.join(tmp, "b.bin")
            f3 = os.path.join(tmp, "c.bin")
            with open(f1, "wb") as fh:
                fh.write(b"ABCDEFGH")
            with open(f2, "wb") as fh:
                fh.write(b"ABCDEFGH")
            with open(f3, "wb") as fh:
                fh.write(b"ABCDEXGH")

            with patch.dict(os.environ, {"XDG_CONFIG_HOME": cfg_home}, clear=False):
                buf = io.StringIO()
                with redirect_stdout(buf):
                    self.assertEqual(cli_main(["--set-name", "MyUsbStation"]), 0)
                self.assertIn("MyUsbStation", buf.getvalue())

                # Compare identical vs modified
                with redirect_stdout(io.StringIO()):
                    self.assertEqual(cli_main(["--compare", f1, f2]), 0)
                    self.assertEqual(cli_main(["--compare", f1, f3]), 1)

                # One-click PDF & JSON reports
                pdf_out = os.path.join(tmp, "report.pdf")
                json_out = os.path.join(tmp, "report.json")
                with redirect_stdout(io.StringIO()):
                    self.assertEqual(cli_main(["--report", pdf_out]), 0)
                    self.assertEqual(cli_main(["--report", json_out]), 0)
                with open(pdf_out, "rb") as fh:
                    self.assertTrue(fh.read(8).startswith(b"%PDF-1.4"))
                with open(json_out, "r", encoding="utf-8") as fh:
                    rep = json.load(fh)
                self.assertEqual(rep["app_name"], "MyUsbStation")

                # Self-test CLI
                st_buf = io.StringIO()
                with redirect_stdout(st_buf):
                    self.assertEqual(cli_main(["--self-test"]), 0)
                self.assertIn("lsblk", st_buf.getvalue())

                # Vault Ultra CLI encrypt & decrypt via env passphrase
                avlt = os.path.join(tmp, "secret.avlt")
                out_dir = os.path.join(tmp, "out")
                with patch.dict(os.environ, {"ANDROFUS_VAULT_PASSWORD": "VaultCliPass!99"}, clear=False):
                    with redirect_stdout(io.StringIO()):
                        self.assertEqual(cli_main(["--vault-encrypt", f1, avlt]), 0)
                        self.assertEqual(cli_main(["--vault-decrypt", avlt, out_dir]), 0)
                with open(os.path.join(out_dir, "a.bin"), "rb") as fh:
                    self.assertEqual(fh.read(), b"ABCDEFGH")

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
        self.assertIn("15-Module Linux USB Engineering Suite", run_cfg.stdout)
        self.assertIn("androfus --menu", run_cfg.stdout)
        self.assertIn("androfus help", run_cfg.stdout)


if __name__ == "__main__":
    unittest.main()
