#!/bin/sh
set -eu

if [ "$(id -u)" -ne 0 ]; then
  echo "Run the installer with sudo." >&2
  exit 1
fi

mode=${1:-docker}
case "$mode" in
  docker|native) if [ "$#" -gt 0 ]; then shift; fi ;;
  *) echo "Usage: bootstrap.sh [docker|native] [--wifi auto|none|interface]" >&2; exit 2 ;;
esac
wifi=auto
if [ "$#" -gt 0 ]; then
  [ "$#" -eq 2 ] && [ "$1" = --wifi ] || { echo "Use --wifi auto, none or an interface name." >&2; exit 2; }
  wifi=$2
fi
if ! command -v apt-get >/dev/null || ! command -v systemctl >/dev/null; then
  echo "Use Raspberry Pi OS or another Debian-based Linux with systemd." >&2
  exit 1
fi

version=0.3.0
workspace=$(mktemp -d)
trap 'rm -rf "$workspace"' EXIT
curl -fLsS --retry 2 --connect-timeout 10 "https://github.com/Ismola/MediaRelay-Edge/archive/refs/tags/v$version.tar.gz" -o "$workspace/edge.tar.gz"
tar -xzf "$workspace/edge.tar.gz" -C "$workspace"
project="$workspace/MediaRelay-Edge-$version"
if [ "$mode" = docker ]; then
  "$project/deploy/install-edge.sh" --wifi "$wifi"
else
  "$project/deploy/systemd/install.sh" edge "$wifi"
fi
