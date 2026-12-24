#!/bin/sh
set -eu

address=$(hostname -I | awk '{print $1}')
printf '\nMediaRelay Edge\n'
printf 'Open http://%s:8080 from a device on the local network.\n' "${address:-127.0.0.1}"
printf 'Local access key: sudo cat /var/lib/mediarelay/access-token\n'
if systemctl is-active --quiet mediarelay-network.service; then
  printf 'When the MediaRelay Wi-Fi hotspot appears, connect and open http://192.168.50.1:8080 if the setup page does not appear.\n'
  printf 'Hotspot password: sudo cat /var/lib/mediarelay-network/hotspot-password\n'
fi
if [ "${1:-docker}" = docker ]; then
  printf 'Pairing code: sudo docker compose -f /etc/mediarelay/docker/compose.yml logs edge\n'
else
  printf 'Pairing code: sudo journalctl -u mediarelay-edge\n'
fi
printf 'You can also find the pairing code under Vinculación when Edge reaches Server.\n'
