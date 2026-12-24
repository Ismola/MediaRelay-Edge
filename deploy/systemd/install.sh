#!/bin/sh
set -eu

if [ "$(id -u)" -ne 0 ]; then
  echo "Run the installer as root." >&2
  exit 1
fi

mode=${1:-edge}
case "$mode" in
  edge|network) ;;
  *) echo "Usage: install.sh [edge|network] [wifi-interface]" >&2; exit 2 ;;
esac
wifi=${2:-none}
case "$wifi" in
  *[!a-zA-Z0-9_.-]*) echo "Invalid interface name." >&2; exit 2 ;;
esac

if [ "$wifi" = auto ]; then
  wifi=none
  if command -v nmcli >/dev/null && systemctl is-active --quiet NetworkManager.service; then
    radios=$(nmcli --terse --fields DEVICE,TYPE,STATE device status | awk -F: '$2 == "wifi" && $3 != "unmanaged" {print $1}')
    case "$radios" in
      "") ;;
      *'
'*) echo "Multiple Wi-Fi interfaces found. Use an explicit interface to enable the hotspot." ;;
      *) wifi=$radios ;;
    esac
  fi
fi
if [ "$wifi" != none ]; then
  nmcli device show "$wifi" >/dev/null
fi

project=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
apt-get update
apt-get install -y --no-install-recommends python3-venv gphoto2 udev
getent group plugdev >/dev/null || groupadd --system plugdev
getent group mediarelay >/dev/null || groupadd --system --gid 10001 mediarelay
[ "$(getent group mediarelay | cut -d: -f3)" = 10001 ]
getent passwd mediarelay >/dev/null || useradd --system --uid 10001 --gid mediarelay --home-dir /var/lib/mediarelay --shell /usr/sbin/nologin mediarelay
[ "$(id -u mediarelay)" = 10001 ]
install -d -m 0750 /etc/mediarelay
install -d -m 0700 -o mediarelay -g mediarelay /var/lib/mediarelay
install -d -m 0755 /opt/mediarelay /run/mediarelay-network /srv/mediarelay/sources
python3 -m venv /opt/mediarelay/venv
package=$project
if [ "$mode" = edge ]; then
  package="$project[edge]"
fi
/opt/mediarelay/venv/bin/pip install --upgrade "$package"
install -m 0644 "$project/deploy/systemd/70-mediarelay-camera.rules" /etc/udev/rules.d/
udevadm control --reload
if [ "$mode" = edge ]; then
  if [ ! -e /etc/mediarelay/edge.env ]; then
    install -m 0640 /dev/null /etc/mediarelay/edge.env
    echo "MEDIARELAY_SOURCES=/srv/mediarelay/sources" > /etc/mediarelay/edge.env
  fi
  install -m 0644 "$project/deploy/systemd/mediarelay-edge.service" /etc/systemd/system/
fi
if [ "$wifi" != none ]; then
  apt-get install -y --no-install-recommends dnsmasq-base
  command -v nmcli >/dev/null
  if [ ! -e /etc/mediarelay/network.env ]; then
    install -m 0600 /dev/null /etc/mediarelay/network.env
    printf 'MEDIARELAY_WIFI_INTERFACE=%s\n' "$wifi" > /etc/mediarelay/network.env
  fi
  install -m 0644 "$project/deploy/systemd/mediarelay-network.service" /etc/systemd/system/
fi
systemctl daemon-reload
if [ "$wifi" != none ]; then
  systemctl enable --now mediarelay-network.service
  systemctl restart mediarelay-network.service
fi
if [ "$mode" = edge ]; then
  systemctl enable --now mediarelay-edge.service
  systemctl restart mediarelay-edge.service
fi

if [ "$mode" = edge ]; then
  "$project/deploy/setup-info.sh" native
fi
