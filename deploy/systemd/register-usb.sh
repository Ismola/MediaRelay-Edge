#!/bin/sh
set -eu

if [ "$(id -u)" -ne 0 ] || [ "$#" -lt 2 ] || [ "$#" -gt 3 ]; then
  echo "Usage: sudo register-usb.sh NAME FILESYSTEM-UUID [--writable]" >&2
  exit 2
fi
label=$1
uuid=$2
case "${3:-}" in
  "") access=ro ;;
  --writable) access=rw ;;
  *) echo "Invalid option. Use --writable or omit it." >&2; exit 2 ;;
esac
case "$label" in
  ""|*[!a-zA-Z0-9_-]*) echo "Invalid source name." >&2; exit 2 ;;
esac
case "$uuid" in
  ""|*[!a-zA-Z0-9-]*) echo "Invalid filesystem UUID." >&2; exit 2 ;;
esac
[ "${#label}" -le 32 ] && [ "${#uuid}" -le 64 ]

project=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
source="/dev/disk/by-uuid/$uuid"
target="/srv/mediarelay/sources/usb-$label"
unit=$(systemd-escape --path --suffix=mount "$target")
rules="/etc/udev/rules.d/72-mediarelay-storage-$label.rules"
unit_path="/etc/systemd/system/$unit"

test -b "$source"
if ! udevadm info -q property -n "$source" | sed -n '/^ID_BUS=usb$/p' | read -r usb; then
  echo "The filesystem must belong to a USB device." >&2
  exit 1
fi
if [ -e "$unit_path" ] || [ -e "$rules" ]; then
  echo "This name is already registered. Use a different label or remove the old registration." >&2
  exit 1
fi
options="$access,nosuid,nodev,noexec,x-systemd.device-bound"
if [ "$access" = rw ]; then
  case "$(lsblk -dnro FSTYPE -- "$source")" in
    vfat|exfat) options="$options,uid=$(id -u mediarelay),gid=$(id -g mediarelay),umask=0077" ;;
  esac
fi

install -d -m 0755 /srv/mediarelay/sources
install -m 0644 "$project/mediarelay-sources.service" /etc/systemd/system/
install -d -m 0755 "$target"
cat > "$unit_path" <<UNIT
[Unit]
Description=MediaRelay USB source $label
DefaultDependencies=no
Requires=mediarelay-sources.service
After=local-fs.target mediarelay-sources.service
Before=umount.target
Conflicts=umount.target
JobTimeoutSec=20s

[Mount]
What=$source
Where=$target
Options=$options
TimeoutSec=15
UNIT
printf 'SUBSYSTEM=="block", ACTION=="add|change", ENV{ID_FS_UUID}=="%s", TAG+="systemd", ENV{SYSTEMD_WANTS}+="%s"\n' "$uuid" "$unit" > "$rules"
systemctl daemon-reload
systemctl enable --now mediarelay-sources.service
udevadm control --reload
systemctl start "$unit"
