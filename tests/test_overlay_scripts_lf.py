from __future__ import annotations

import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
OVERLAY = REPO_ROOT / "config" / "ax6600" / "custom-overlay"


class OverlayScriptLineEndingTests(unittest.TestCase):
    def test_overlay_shebang_scripts_use_lf(self) -> None:
        bad = []
        for path in sorted(OVERLAY.rglob("*")):
            if not path.is_file():
                continue
            data = path.read_bytes()
            if data.startswith(b"#!") and b"\r" in data:
                bad.append(str(path.relative_to(REPO_ROOT)))
        self.assertEqual(bad, [], "CRLF line endings break BusyBox shebangs")

    def test_first_boot_script_has_no_carriage_returns(self) -> None:
        script = OVERLAY / "etc" / "uci-defaults" / "95-athena-overlay-setup"
        data = script.read_bytes()
        self.assertTrue(data.startswith(b"#!/bin/sh\n"))
        self.assertNotIn(b"\r", data)


if __name__ == "__main__":
    unittest.main()
