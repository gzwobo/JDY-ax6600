from __future__ import annotations

import argparse
import re
from pathlib import Path

from common import REPO_ROOT, load_yaml, write_text


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Render runtime uci-defaults overlays from the AX6600 control plane."
    )
    parser.add_argument("--manifest", default="targets/ax6600/manifest.yml")
    parser.add_argument("--feeds", default="feeds/custom.conf")
    parser.add_argument(
        "--output",
        default="build/ax6600/runtime-overlay/etc/uci-defaults/99-ax6600-defaults",
    )
    return parser.parse_args()


def shell_quote(value: str) -> str:
    return "'" + value.replace("'", "'\"'\"'") + "'"


def custom_feed_names(path: Path) -> list[str]:
    names: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        parts = stripped.split()
        if len(parts) < 3 or parts[0] != "src-git":
            raise ValueError(f"unsupported custom feed declaration: {line}")
        name = parts[1]
        if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", name):
            raise ValueError(f"invalid custom feed name: {name!r}")
        names.append(name)
    return names


def main() -> int:
    args = parse_args()
    manifest = load_yaml(REPO_ROOT / args.manifest)
    defaults = manifest["network_defaults"]
    # ax6600-source feeds.conf.default declares these third-party feeds, whose
    # packages are compiled into the image but have no remote APK index at
    # downloads.immortalwrt.org (requesting them yields 404 / wget error 8).
    local_only_feeds = custom_feed_names(REPO_ROOT / args.feeds) + [
        "nss_packages",
        "sqm_scripts_nss",
    ]

    lan_ip = shell_quote(defaults["lan_ip"])
    ssid = shell_quote(defaults["ssid"])
    theme_path = shell_quote(f"/luci-static/{defaults['theme']}")
    luci_lang = shell_quote(defaults.get("luci_lang", "zh_cn"))
    feed_list = shell_quote(" ".join(local_only_feeds))

    script = "\n".join(
        [
            "#!/bin/sh",
            "set -eu",
            "",
            f"LAN_IP={lan_ip}",
            "LAN_NETMASK='255.255.255.0'",
            f"SSID={ssid}",
            f"THEME_PATH={theme_path}",
            f"LUCI_LANG={luci_lang}",
            f"LOCAL_ONLY_FEEDS={feed_list}",
            "FIRSTBOOT_MARK='/etc/ax6600-firstboot-applied'",
            "",
            "# ------------------------------------------------------------------",
            "# 1) LAN address: force 192.168.2.1 on a fresh flash; on a preserved-",
            "#    config sysupgrade only seed a missing address so user values survive.",
            "# ------------------------------------------------------------------",
            "if [ ! -f \"$FIRSTBOOT_MARK\" ] || [ -z \"$(uci -q get network.lan.ipaddr 2>/dev/null || true)\" ]; then",
            "  uci -q set network.lan.proto='static'",
            "  uci -q set network.lan.ipaddr=\"$LAN_IP\"",
            "  uci -q set network.lan.netmask=\"$LAN_NETMASK\"",
            "  uci -q commit network",
            "fi",
            "",
            "# On a fresh flash, make sure br-lan carries the four LAN ports even if",
            "# board_detect/config_generate regressed. Never touch a preserved config.",
            "if [ ! -f \"$FIRSTBOOT_MARK\" ]; then",
            "  [ -n \"$(uci -q get network.lan.device 2>/dev/null || true)\" ] || uci -q set network.lan.device='br-lan'",
            "  BR_LAN=''",
            "  for section in $(uci show network 2>/dev/null | sed -n 's/^network\\.\\([^.=]*\\)=device$/\\1/p'); do",
            "    if [ \"$(uci -q get \"network.${section}.name\" 2>/dev/null || true)\" = 'br-lan' ]; then",
            "      BR_LAN=\"$section\"",
            "      break",
            "    fi",
            "  done",
            "  if [ -z \"$BR_LAN\" ]; then",
            "    BR_LAN=\"$(uci -q add network device)\"",
            "    uci -q set \"network.${BR_LAN}.name=br-lan\"",
            "    uci -q set \"network.${BR_LAN}.type=bridge\"",
            "    uci -q set network.lan.device='br-lan'",
            "  fi",
            "  if [ -z \"$(uci -q get \"network.${BR_LAN}.ports\" 2>/dev/null || true)\" ]; then",
            "    for port in lan1 lan2 lan3 lan4; do uci -q add_list \"network.${BR_LAN}.ports=$port\"; done",
            "  fi",
            "  uci -q commit network",
            "fi",
            "",
            "# ------------------------------------------------------------------",
            "# 2) Chinese LuCI by default. Upstream /etc/config/luci ships",
            "#    option lang 'auto', which follows a browser's Accept-Language and",
            "#    renders English even when all zh-cn packages are installed.",
            "#    On sysupgrade keep-config, only replace an empty/'auto' placeholder;",
            "#    an explicit user language choice is never overwritten.",
            "# ------------------------------------------------------------------",
            "CURRENT_LANG=\"$(uci -q get luci.main.lang 2>/dev/null || true)\"",
            "if [ ! -f \"$FIRSTBOOT_MARK\" ] || [ -z \"$CURRENT_LANG\" ] || [ \"$CURRENT_LANG\" = 'auto' ]; then",
            "  uci -q set luci.main.lang=\"$LUCI_LANG\"",
            "  uci -q commit luci",
            "fi",
            "if [ -z \"$(uci -q get luci.main.mediaurlbase 2>/dev/null || true)\" ]; then",
            "  uci -q set luci.main.mediaurlbase=\"$THEME_PATH\"",
            "  uci -q commit luci",
            "fi",
            "",
            "# ------------------------------------------------------------------",
            "# 3) First-boot LAN DHCP + firewall self-healing.",
            "#    Guarantees the wired PC obtains an IP and can reach 192.168.2.1",
            "#    even if an upstream/firewall template regresses. Skipped on",
            "#    preserved-config upgrades thanks to the keep.d marker.",
            "# ------------------------------------------------------------------",
            "if [ ! -f \"$FIRSTBOOT_MARK\" ]; then",
            "  uci -q set dhcp.lan=dhcp",
            "  uci -q set dhcp.lan.interface='lan'",
            "  uci -q set dhcp.lan.ignore='0'",
            "  uci -q set dhcp.lan.start='100'",
            "  uci -q set dhcp.lan.limit='150'",
            "  uci -q set dhcp.lan.leasetime='12h'",
            "  uci -q set dhcp.lan.dhcpv4='server'",
            "  uci -q set dhcp.lan.ra='server'",
            "  uci -q set dhcp.lan.dhcpv6='disabled'",
            "  uci -q delete dhcp.lan.dhcp_option 2>/dev/null || true",
            "  uci -q add_list dhcp.lan.dhcp_option=\"3,$LAN_IP\"",
            "  uci -q add_list dhcp.lan.dhcp_option=\"6,$LAN_IP\"",
            "  uci -q set dhcp.wan.ignore='1'",
            "  uci -q commit dhcp",
            "",
            "  for section in $(uci show firewall 2>/dev/null | sed -n 's/^firewall\\.\\([^.=]*\\)=defaults$/\\1/p'); do",
            "    uci -q set \"firewall.${section}.output=ACCEPT\"",
            "    # Software flow offload keeps throughput; NSS hardware flow offload is",
            "    # disabled on first boot because it can break DHCP-assigned IPv4 leases",
            "    # on this platform. Users can re-enable it in LuCI > Firewall > General.",
            "    uci -q set \"firewall.${section}.flow_offloading=1\"",
            "    uci -q set \"firewall.${section}.flow_offloading_hw=0\"",
            "  done",
            "",
            "  LAN_ZONE=''",
            "  for section in $(uci show firewall 2>/dev/null | sed -n 's/^firewall\\.\\([^.=]*\\)=zone$/\\1/p'); do",
            "    if [ \"$(uci -q get \"firewall.${section}.name\" 2>/dev/null || true)\" = 'lan' ]; then",
            "      LAN_ZONE=\"$section\"",
            "      break",
            "    fi",
            "  done",
            "  if [ -z \"$LAN_ZONE\" ]; then",
            "    LAN_ZONE=\"$(uci -q add firewall zone)\"",
            "    uci -q set \"firewall.${LAN_ZONE}.name=lan\"",
            "    uci -q add_list \"firewall.${LAN_ZONE}.network=lan\"",
            "  fi",
            "  uci -q set \"firewall.${LAN_ZONE}.input=ACCEPT\"",
            "  uci -q set \"firewall.${LAN_ZONE}.output=ACCEPT\"",
            "  uci -q set \"firewall.${LAN_ZONE}.forward=ACCEPT\"",
            "",
            "  uci -q set firewall.ax6600_allow_lan_dhcp=rule",
            "  uci -q set firewall.ax6600_allow_lan_dhcp.name='Allow-AX6600-LAN-DHCP'",
            "  uci -q set firewall.ax6600_allow_lan_dhcp.src='lan'",
            "  uci -q set firewall.ax6600_allow_lan_dhcp.proto='udp'",
            "  uci -q set firewall.ax6600_allow_lan_dhcp.dest_port='67-68'",
            "  uci -q set firewall.ax6600_allow_lan_dhcp.target='ACCEPT'",
            "",
            "  uci -q set firewall.ax6600_allow_lan_admin=rule",
            "  uci -q set firewall.ax6600_allow_lan_admin.name='Allow-AX6600-LAN-Admin'",
            "  uci -q set firewall.ax6600_allow_lan_admin.src='lan'",
            "  uci -q set firewall.ax6600_allow_lan_admin.proto='tcp'",
            "  uci -q set firewall.ax6600_allow_lan_admin.dest_port='22 80 443'",
            "  uci -q set firewall.ax6600_allow_lan_admin.target='ACCEPT'",
            "  uci -q commit firewall",
            "",
            "  [ -x /etc/init.d/dnsmasq ] && /etc/init.d/dnsmasq enable >/dev/null 2>&1 || true",
            "  [ -x /etc/init.d/firewall ] && /etc/init.d/firewall enable >/dev/null 2>&1 || true",
            "",
            "  # 99-default-wifi consumes this flag once to seed country CN + the default SSID.",
            "  touch /etc/ax6600-wifi-defaults-pending",
            "fi",
            "",
            "# ------------------------------------------------------------------",
            "# 4) Wi-Fi SSID seeding (only when a wifi-iface has no SSID yet).",
            "#    Guarded: a missing /etc/config/wireless must not abort the script",
            "#    before the firstboot marker and feed policy are applied.",
            "# ------------------------------------------------------------------",
            "if [ -f /etc/config/wireless ]; then",
            "  for section in $(uci show wireless 2>/dev/null | sed -n \"s/^wireless\\.\\([^=]*\\)=wifi-iface$/\\1/p\"); do",
            "    if [ -z \"$(uci -q get \"wireless.${section}.ssid\" 2>/dev/null || true)\" ]; then",
            "      uci -q set \"wireless.${section}.ssid=${SSID}\"",
            "    fi",
            "  done",
            "  uci -q commit wireless || true",
            "fi",
            "",
            "# ------------------------------------------------------------------",
            "# 5) Custom feeds are compiled into the image and do not publish compatible",
            "#    remote APK indexes. Disable their generated repository entries on first boot.",
            "# ------------------------------------------------------------------",
            "for repo_file in /etc/apk/repositories /etc/apk/repositories.d/distfeeds.list; do",
            "  [ -f \"${repo_file}\" ] || continue",
            "  for feed in ${LOCAL_ONLY_FEEDS}; do",
            "    sed -i \"\\|/${feed}/packages\\.adb$| { /^[[:space:]]*#/! s|^|# |; }\" \"${repo_file}\"",
            "  done",
            "done",
            "",
            "touch \"$FIRSTBOOT_MARK\"",
            "rm -f /etc/uci-defaults/99-ax6600-defaults",
            "",
        ]
    )

    output = REPO_ROOT / args.output
    write_text(output, script)
    output.chmod(0o755)
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
