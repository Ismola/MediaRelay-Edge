import http.server
import json
import logging
import os
import queue
import re
import secrets
import shutil
import socketserver
import subprocess
import threading
import time
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

import httpx

from .portal import ADDRESS, Portal
from .web import private_write

LOG = logging.getLogger(__name__)
PROFILE_ROOT = Path("/etc/NetworkManager/system-connections")
NM_ENV = {**os.environ, "LC_ALL": "C"}
HOTSPOT_MODES = {"no_internet", "always"}


def nm(*args, timeout=16):
    return subprocess.run(
        ["nmcli", "--wait", str(timeout - 2), *args],
        capture_output=True,
        encoding="utf-8",
        env=NM_ENV,
        timeout=timeout,
        check=True,
    ).stdout.strip()


def validate_wifi(ssid, password, priority):
    if (
        not isinstance(ssid, str)
        or not ssid
        or ssid != ssid.strip()
        or len(ssid.encode()) > 32
        or any(ord(char) < 32 or ord(char) == 127 for char in ssid)
        or not isinstance(password, str)
        or not re.fullmatch(r"[ -~]{8,63}", password)
        or not isinstance(priority, int)
        or not 0 <= priority <= 100
    ):
        raise ValueError("invalid Wi-Fi configuration")


def escape(value):
    return value.replace("\\", "\\\\").replace(" ", "\\s")


class Manager:
    def __init__(self):
        self.interface = os.environ["MEDIARELAY_WIFI_INTERFACE"]
        if not re.fullmatch(r"[a-zA-Z0-9_.-]{1,15}", self.interface):
            raise ValueError("invalid interface")
        root = Path(
            os.environ.get("MEDIARELAY_NETWORK_STATE", "/var/lib/mediarelay-network")
        )
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        password_file = root / "hotspot-password"
        if not password_file.exists():
            private_write(password_file, secrets.token_urlsafe(15) + "\n")
        machine = Path("/etc/machine-id").read_text().strip()[-6:]
        ssid = os.environ.get("MEDIARELAY_HOTSPOT_SSID", "MediaRelay-" + machine)
        password = password_file.read_text().strip()
        validate_wifi(ssid, password, 0)
        self.wifi_ssid = ssid
        self.hotspot_password = password
        self.portal = (
            Portal(
                self.interface,
                int(os.environ.get("MEDIARELAY_PORTAL_TARGET_PORT", "8080")),
            )
            if os.environ.get("MEDIARELAY_CAPTIVE_PORTAL", "1") == "1"
            and shutil.which("dnsmasq")
            else None
        )
        self.hotspot = self.profile(ssid, password, ap=True)
        self.preferred = root / "known"
        self.mode_file = root / "hotspot-mode"
        self.hotspot_mode = (
            self.mode_file.read_text().strip()
            if self.mode_file.exists()
            else os.environ.get("MEDIARELAY_HOTSPOT_MODE", "no_internet")
        )
        if self.hotspot_mode not in HOTSPOT_MODES:
            raise ValueError("Invalid hotspot policy")
        self.hotspot_active = False
        self.internet_available = None
        self.state = "checking"
        self.online_checks = 0
        self.offline_checks = 0
        self.last_retry = time.monotonic()
        self.interval = max(15, int(os.environ.get("MEDIARELAY_PROBE_INTERVAL", "20")))
        self.retry_after = max(
            60, int(os.environ.get("MEDIARELAY_WIFI_RETRY_INTERVAL", "300"))
        )
        self.probes = os.environ.get(
            "MEDIARELAY_CONNECTIVITY_URLS",
            "https://connectivitycheck.gstatic.com/generate_204,https://www.cloudflare.com/cdn-cgi/trace",
        ).split(",")
        if not all(probe.startswith("https://") for probe in self.probes):
            raise ValueError("connectivity probes must use HTTPS")
        self.tasks = queue.Queue(maxsize=1)

    def profile(self, ssid, password, priority=10, *, ap=False):
        suffix = "hotspot" if ap else "wifi:" + ssid
        identifier = str(
            uuid5(NAMESPACE_URL, "mediarelay:" + self.interface + ":" + suffix)
        )
        keyfile = PROFILE_ROOT / f"mediarelay-{identifier}.nmconnection"
        if ap:
            method = "manual" if self.portal else "shared"
            ipv4 = f"method={method}\naddress1={ADDRESS}/24\nnever-default=true"
        else:
            ipv4 = "method=auto"
        profile = "\n".join(
            [
                "[connection]",
                f"id=MediaRelay {'Hotspot' if ap else identifier[:8]}",
                f"uuid={identifier}",
                "type=wifi",
                f"interface-name={self.interface}",
                f"autoconnect={'false' if ap else 'true'}",
                f"autoconnect-priority={priority}",
                "[wifi]",
                f"ssid={escape(ssid)}",
                f"mode={'ap' if ap else 'infrastructure'}",
                "[wifi-security]",
                "key-mgmt=wpa-psk",
                f"psk={escape(password)}",
                "[ipv4]",
                ipv4,
                "[ipv6]",
                "method=disabled" if ap else "method=auto",
                "",
            ]
        )
        previous = keyfile.read_text() if keyfile.exists() else None
        private_write(keyfile, profile)
        nm("connection", "load", str(keyfile))
        return identifier, keyfile, previous

    def active(self):
        for line in nm(
            "-t", "-f", "UUID,DEVICE", "connection", "show", "--active"
        ).splitlines():
            identifier, _, interface = line.partition(":")
            if interface == self.interface:
                return identifier
        return None

    def internet(self):
        with httpx.Client(timeout=4, trust_env=False) as client:
            for url in self.probes:
                try:
                    with client.stream("GET", url) as response:
                        if response.status_code == 204:
                            return True
                        if response.status_code == 200 and url.endswith(
                            "/cdn-cgi/trace"
                        ):
                            first = next(response.iter_raw(), b"")
                            if first.startswith(b"fl="):
                                return True
                except httpx.RequestError:
                    continue
        return False

    def activate_hotspot(self):
        identifier = self.hotspot[0]
        if self.active() != identifier or (self.portal and not self.portal.active):
            nm(
                "connection",
                "up",
                "uuid",
                identifier,
                "ifname",
                self.interface,
                timeout=25,
            )
        if self.portal:
            try:
                self.portal.start()
            except OSError:
                LOG.warning("hotspot_portal_unavailable")
                self.portal.stop()
                self.portal = None
                self.hotspot = self.profile(
                    self.wifi_ssid, self.hotspot_password, ap=True
                )
                nm(
                    "connection",
                    "up",
                    "uuid",
                    identifier,
                    "ifname",
                    self.interface,
                    timeout=25,
                )
        self.hotspot_active = True
        self.state = "hotspot"

    def join(self, ssid, password, priority):
        active = self.active()
        self.state = "connecting"
        identifier, keyfile, previous = self.profile(ssid, password, priority)
        if self.portal:
            self.portal.stop()
        try:
            nm(
                "connection",
                "up",
                "uuid",
                identifier,
                "ifname",
                self.interface,
                timeout=35,
            )
            if not self.internet():
                raise RuntimeError("no_internet")
        except (RuntimeError, subprocess.SubprocessError):
            if previous is None:
                nm("connection", "delete", "uuid", identifier)
            else:
                private_write(keyfile, previous)
                nm("connection", "load", str(keyfile))
            if active == self.hotspot[0]:
                self.activate_hotspot()
                return
            if active:
                nm(
                    "connection",
                    "up",
                    "uuid",
                    active,
                    "ifname",
                    self.interface,
                    timeout=35,
                )
            self.state = (
                "hotspot" if self.active() == self.hotspot[0] else "join_failed"
            )
            self.hotspot_active = self.state == "hotspot"
            return
        self.remember(identifier, priority)
        self.online_checks = 1
        self.offline_checks = 0
        self.hotspot_active = False
        self.internet_available = True
        self.state = "online"

    def known(self):
        return json.loads(self.preferred.read_text()) if self.preferred.exists() else []

    def remember(self, identifier, priority):
        known = self.known()
        known = [row for row in known if row[1] != identifier]
        known.append([priority, identifier])
        private_write(self.preferred, json.dumps(sorted(known, reverse=True)))

    def set_policy(self, mode):
        if mode not in HOTSPOT_MODES:
            raise ValueError("Invalid hotspot policy")
        private_write(self.mode_file, mode + "\n")
        self.hotspot_mode = mode
        self.online_checks = 0
        self.offline_checks = 0

    def reconcile(self):
        hotspot = self.hotspot[0]
        active = self.active()
        if active != hotspot and self.portal:
            self.portal.stop()
        if self.hotspot_mode == "always":
            self.activate_hotspot()
            self.internet_available = self.internet()
            return
        self.hotspot_active = active == hotspot
        self.internet_available = self.internet()
        if self.internet_available:
            self.online_checks += 1
            self.offline_checks = 0
            if active == hotspot and self.online_checks >= 2:
                if self.portal:
                    self.portal.stop()
                nm("connection", "down", "uuid", hotspot)
                self.hotspot_active = False
            self.state = "online"
            return
        self.online_checks = 0
        self.offline_checks += 1
        if self.offline_checks < 2:
            self.state = "checking"
            return
        if active == hotspot and time.monotonic() - self.last_retry < self.retry_after:
            self.activate_hotspot()
            return
        self.last_retry = time.monotonic()
        if active == hotspot and self.preferred.exists():
            if self.portal:
                self.portal.stop()
            for _, identifier in self.known():
                try:
                    nm(
                        "connection",
                        "up",
                        "uuid",
                        identifier,
                        "ifname",
                        self.interface,
                        timeout=27,
                    )
                    if self.internet():
                        self.hotspot_active = False
                        self.internet_available = True
                        self.state = "online"
                        return
                except subprocess.SubprocessError:
                    continue
        self.activate_hotspot()

    def work(self):
        interval = 0
        while True:
            try:
                try:
                    operation, request = self.tasks.get(timeout=interval)
                except queue.Empty:
                    self.reconcile()
                else:
                    if operation == "policy":
                        self.set_policy(request["mode"])
                        self.reconcile()
                    elif operation == "remember":
                        identifier, _, _ = self.profile(**request)
                        self.remember(identifier, request["priority"])
                    elif self.hotspot_mode == "no_internet":
                        self.join(**request)
            except (OSError, ValueError, subprocess.SubprocessError):
                self.state = "error"
                LOG.warning("network_operation_failed")
            interval = self.interval


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, fmt, *values):
        pass

    def reply(self, body, status=200):
        payload = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        manager = self.server.manager
        if self.path == "/status":
            self.reply(
                {
                    "state": manager.state,
                    "interface": manager.interface,
                    "hotspot_ssid": manager.wifi_ssid,
                    "hotspot_mode": manager.hotspot_mode,
                    "hotspot_active": manager.hotspot_active,
                    "internet": manager.internet_available,
                    "portal_active": bool(manager.portal and manager.portal.active),
                }
            )
        elif self.path == "/known":
            networks = []
            for priority, identifier in manager.known():
                try:
                    ssid = nm(
                        "-g",
                        "802-11-wireless.ssid",
                        "connection",
                        "show",
                        "uuid",
                        identifier,
                        timeout=4,
                    )
                except subprocess.SubprocessError:
                    continue
                if ssid:
                    networks.append({"ssid": ssid, "priority": priority})
            self.reply({"networks": networks})
        elif self.path == "/scan":
            try:
                output = nm(
                    "-t",
                    "-e",
                    "no",
                    "-f",
                    "SSID",
                    "device",
                    "wifi",
                    "list",
                    "ifname",
                    manager.interface,
                    "--rescan",
                    "no",
                    timeout=4,
                )
                self.reply({"ssids": sorted(set(filter(None, output.splitlines())))})
            except subprocess.SubprocessError:
                self.reply({"error": "scan_unavailable"}, 503)
        else:
            self.reply({}, 404)

    def do_POST(self):
        if self.path not in {"/join", "/policy"}:
            self.reply({}, 404)
            return
        manager = self.server.manager
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 1 <= length <= 2048:
                raise ValueError
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise ValueError
            if self.path == "/policy":
                if (
                    not isinstance(body, dict)
                    or set(body) != {"mode"}
                    or body["mode"] not in HOTSPOT_MODES
                ):
                    raise ValueError
                manager.tasks.put_nowait(("policy", body))
            else:
                save_only = body.pop("save_only", False)
                if not isinstance(save_only, bool):
                    raise ValueError
                validate_wifi(**body)
                if manager.hotspot_mode == "always" and not save_only:
                    self.reply({"error": "hotspot_radio_reserved"}, 409)
                    return
                manager.tasks.put_nowait(("remember" if save_only else "join", body))
        except (ValueError, TypeError):
            self.reply({"error": "invalid_network_request"}, 422)
        except queue.Full:
            self.reply({"error": "network_operation_pending"}, 409)
        else:
            self.reply({"status": "scheduled"}, 202)


def run():
    manager = Manager()
    socket = Path(
        os.environ.get(
            "MEDIARELAY_NETWORK_SOCKET", "/run/mediarelay-network/network.sock"
        )
    )
    socket.unlink(missing_ok=True)
    with socketserver.UnixStreamServer(str(socket), Handler) as server:
        server.manager = manager
        os.chown(socket, 0, int(os.environ.get("MEDIARELAY_EDGE_GID", "10001")))
        socket.chmod(0o660)
        threading.Thread(target=manager.work, daemon=True).start()
        server.serve_forever()
