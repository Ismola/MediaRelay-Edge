#!/bin/sh
set -eu

usage() {
  echo 'Usage: sudo deploy/install-edge.sh [--wifi auto|none|INTERFACE] [--image IMAGE]'
}

if [ "$(id -u)" -ne 0 ]; then
  usage >&2
  exit 1
fi

wifi=auto
image=
while [ "$#" -gt 0 ]; do
  case "$1" in
    --wifi|--image)
      [ "$#" -ge 2 ] || { usage >&2; exit 2; }
      case "$1" in --wifi) wifi=$2 ;; --image) image=$2 ;; esac
      shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) usage >&2; exit 2 ;;
  esac
done

project=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
version=$(sed -n 's/^version = "\([0-9][0-9.]*\)"/\1/p' "$project/pyproject.toml")
image=${image:-ghcr.io/ismola/mediarelay-edge:$version}
case "$image" in
  *[!a-zA-Z0-9./:_@-]*) echo "Invalid image reference." >&2; exit 2 ;;
esac
case "$(uname -m)" in
  aarch64|x86_64) ;;
  *) echo "Use a 64-bit OS (ARM64 or AMD64)." >&2; exit 1 ;;
esac
if ! command -v apt-get >/dev/null || ! command -v systemctl >/dev/null; then
  echo "This installer expects Raspberry Pi OS or another Debian system with systemd." >&2
  exit 1
fi
if systemctl is-active --quiet mediarelay-edge.service; then
  echo "A native MediaRelay Edge service is running. Stop it before switching to Docker." >&2
  exit 1
fi

if ! command -v docker >/dev/null; then
  apt-get update
  apt-get install -y --no-install-recommends docker.io
fi
if ! docker compose version >/dev/null 2>&1; then
  apt-get update
  compose_package=$(apt-cache policy docker-compose-plugin | awk '/Candidate:/ {print $2; exit}')
  if [ -n "$compose_package" ] && [ "$compose_package" != "(none)" ]; then
    apt-get install -y --no-install-recommends docker-compose-plugin
  else
    apt-get install -y --no-install-recommends docker-compose
  fi
fi
if ! docker compose up --help | grep -q -- '--wait'; then
  echo "Docker Compose v2 with --wait support is required. Install its plugin and rerun." >&2
  exit 1
fi
systemctl enable --now docker.service

if [ "$wifi" = auto ]; then
  wifi=none
  if command -v nmcli >/dev/null && systemctl is-active --quiet NetworkManager.service; then
    radios=$(nmcli --terse --fields DEVICE,TYPE,STATE device status | awk -F: '$2 == "wifi" && $3 != "unmanaged" {print $1}')
    case "$radios" in
      "") ;;
      *'
'*) echo "Multiple Wi-Fi interfaces found. Use --wifi INTERFACE to enable the hotspot." ;;
      *) wifi=$radios ;;
    esac
  fi
fi
if [ "$wifi" = none ]; then
  "$project/deploy/systemd/install.sh" network
else
  nmcli device show "$wifi" >/dev/null
  "$project/deploy/systemd/install.sh" network "$wifi"
fi

deployment=/etc/mediarelay/docker
install -d -m 0750 "$deployment"
install -m 0644 "$project/deploy/docker/edge.compose.yml" "$deployment/compose.yml"
if [ ! -e "$deployment/.env" ]; then
  cat > "$deployment/.env" <<'ENV'
MEDIARELAY_ROOT=/var/lib/mediarelay
MEDIARELAY_SOURCE_DIR=/srv/mediarelay/sources
ENV
  chmod 0600 "$deployment/.env"
fi
if [ -r /proc/device-tree/model ] && ! grep -q '^MEDIARELAY_HARDWARE_MODEL=' "$deployment/.env"; then
  model=$(LC_ALL=C tr -cd 'A-Za-z0-9 .()+/_-' < /proc/device-tree/model)
  if [ -n "$model" ]; then
    printf 'MEDIARELAY_HARDWARE_MODEL=%s\n' "$model" >> "$deployment/.env"
  fi
fi
docker compose --project-name mediarelay-edge --project-directory "$deployment" --env-file "$deployment/.env" -f "$deployment/compose.yml" config --quiet
MEDIARELAY_EDGE_IMAGE="$image" docker compose --project-name mediarelay-edge --project-directory "$deployment" --env-file "$deployment/.env" -f "$deployment/compose.yml" up -d --pull always --wait --wait-timeout 90
sed -i '/^MEDIARELAY_EDGE_IMAGE=/d' "$deployment/.env"
printf 'MEDIARELAY_EDGE_IMAGE=%s\n' "$image" >> "$deployment/.env"

address=$(hostname -I | awk '{print $1}')
printf '\nOpen http://%s:8080 from the same local network.\n' "${address:-127.0.0.1}"
printf 'Read the local access key with sudo cat /var/lib/mediarelay/access-token\n'
if [ "$wifi" != none ]; then
  printf 'When the hotspot is active, open http://192.168.50.1:8080 and get its Wi-Fi key with\n'
  printf 'sudo cat /var/lib/mediarelay-network/hotspot-password\n'
fi
