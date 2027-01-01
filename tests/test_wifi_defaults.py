from __future__ import annotations

import sys
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from common import load_yaml  # noqa: E402


OVERLAY = REPO_ROOT / "config" / "ax6600" / "custom-overlay"
WIFI_SCRIPT = OVERLAY / "etc" / "uci-defaults" / "99-default-wifi"


class DefaultWifiScriptTests(unittest.TestCase):
    def test_script_is_lf_shebang(self) -> None:
        data = WIFI_SCRIPT.read_bytes()
        self.assertTrue(data.startswith(b"#!/bin/sh\n"))
        self.assertNotIn(b"\r", data)

    def test_script_seeds_cn_country_and_default_ap(self) -> None:
        text = WIFI_SCRIPT.read_text(encoding="utf-8")
        for marker in (
            "WIFI_PENDING='/etc/ax6600-wifi-defaults-pending'",
            "WIFI_COUNTRY='CN'",
            'uci -q set "wireless.${section}.country=${WIFI_COUNTRY}"',
            'uci -q set "wireless.${section}.cell_density=0"',
            "upgrade_htmode \"$section\" '40'",
            "upgrade_htmode \"$section\" '80'",
            'uci -q set "wireless.${section}.acs_exclude_dfs=1"',
            'uci -q set "wireless.${section}.legacy_rates=0"',
            'uci -q set "wireless.${section}.ssid=${WIFI_SSID}"',
            'uci -q set "wireless.${section}.encryption=psk2+ccmp"',
            'uci -q set "wireless.${section}.key=${WIFI_KEY}"',
            'uci -q set "wireless.${section}.ieee80211w=1"',
            "uci -q commit wireless",
            '[ -f "$WIFI_PENDING" ] || exit 0',
        ):
            self.assertIn(marker, text)

    def test_script_does_not_embed_quotes_inside_uci_values(self) -> None:
        # uci stores everything after '=' literally: `uci set "a.b='0'"`
        # would persist the value `'0'` including quotes and make config_get_bool
        # treat it as truthy. Guard against that writing style forever.
        import re

        for path in (WIFI_SCRIPT,):
            text = path.read_text(encoding="utf-8")
            bad = re.findall(r'"[^"\n]*=\'[^"\n]*\'"', text)
            self.assertEqual(bad, [], f"quoted uci values in {path}: {bad}")

    def test_script_ssid_and_key_match_manifest(self) -> None:
        manifest = load_yaml(REPO_ROOT / "targets" / "ax6600" / "manifest.yml")
        defaults = manifest["network_defaults"]
        text = WIFI_SCRIPT.read_text(encoding="utf-8")
        self.assertIn(f"WIFI_SSID='{defaults['ssid']}'", text)
        self.assertIn(f"WIFI_KEY='{defaults['wifi_password_hint']}'", text)


class WifiTemplatePatchTests(unittest.TestCase):
    def test_legacy_settings_switches_mac80211_uc_country_fallback_to_cn(self) -> None:
        script = (REPO_ROOT / "scripts" / "legacy_settings.sh").read_text(encoding="utf-8")
        self.assertIn("configured_country || 'US'/configured_country || 'CN'", script)
        self.assertIn("country = board.wlan.defaults.country || 'CN';", script)
        self.assertNotIn("DEFAULT_WIFI_SCRIPT", script)


if __name__ == "__main__":
    unittest.main()
