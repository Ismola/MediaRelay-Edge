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
WIFI_SECURITY = {"personal", "sae", "open"}
HOTSPOT_SECURITY = {"personal", "open"}


def nm(*args, timeout=16):
    return subprocess.run(
        ["nmcli", "--wait", str(timeout - 2), *args],
        capture_output=True,
        encoding="utf-8",
        env=NM_ENV,
        timeout=timeout,
        check=True,
    ).stdout.strip()


def validate_wifi(ssid, password, priority, security="personal", hidden=False):
    if (
        not isinstance(ssid, str)
        or not ssid
        or ssid != ssid.strip()
        or len(ssid.encode()) > 32
        or any(ord(char) < 32 or ord(char) == 127 for char in ssid)
        or security not in WIFI_SECURITY
        or not isinstance(password, str)
        or (security == "open" and password != "")
        or (security != "open" and not re.fullmatch(r"[ -~]{8,63}", password))
        or type(priority) is not int
        or not 0 <= priority <= 100
        or not isinstance(hidden, bool)
    ):
        raise ValueError("invalid Wi-Fi configuration")


def escape(value):
    return value.replace("\\", "\\\\").replace(" ", "\\s")


def scan_networks(output):
    networks = {}
    for line in output.splitlines():
        parts = line.rsplit(":", 2)
        if len(parts) != 3:
            continue
        escaped_ssid, strength, flags = parts
        ssid = re.sub(r"\\([:\\])", r"\1", escaped_ssid)
        if not ssid or not strength.isdecimal():
            continue
        if flags in {"", "--"}:
            security = "open"
        elif any(flag in flags for flag in ("802.1X", "WEP", "OWE")):
            security = "unsupported"
        elif flags == "WPA3":
            security = "sae"
        elif "WPA2" in flags or "WPA3" in flags:
            security = "personal"
        else:
            security = "unsupported"
        signal = min(100, int(strength))
        key = (ssid, security)
        if key not in networks or signal > networks[key]["signal"]:
            networks[key] = {"ssid": ssid, "security": security, "signal": signal}
    return sorted(networks.values(), key=lambda item: (-item["signal"], item["ssid"]))


class Manager:
    def __init__(self):
        self.interface = os.environ["MEDIARELAY_WIFI_INTERFACE"]
        if not re.fullmatch(r"[a-zA-Z0-9_.-]{1,15}", self.interface):
            raise ValueError("invalid interface")
        root = Path(
            os.environ.get("MEDIARELAY_NETWORK_STATE", "/var/lib/mediarelay-network")
        )
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.password_file = root / "hotspot-password"
        self.security_file = root / "hotspot-security"
        if not self.password_file.exists():
            private_write(self.password_file, secrets.token_urlsafe(15) + "\n")
        machine = Path("/etc/machine-id").read_text().strip()[-6:]
        ssid = os.environ.get("MEDIARELAY_HOTSPOT_SSID", "MediaRelay-" + machine)
        password = self.password_file.read_text().rstrip("\n")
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
        self.hotspot_security = (
            self.security_file.read_text().strip()
            if self.security_file.exists() and self.portal
            else "personal"
        )
        if self.hotspot_security not in HOTSPOT_SECURITY:
            raise ValueError("Invalid hotspot security")
        self.hotspot = self.hotspot_profile()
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
        self.active_ssid = None
        self.join_issue = None
        self.hotspot_issue = None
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

    def profile(
        self,
        ssid,
        password,
        priority=10,
        *,
        ap=False,
        security="personal",
        hidden=False,
    ):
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
        security_fields = (
            [
                "[wifi-security]",
                f"key-mgmt={'sae' if security == 'sae' else 'wpa-psk'}",
                f"psk={escape(password)}",
            ]
            if security != "open"
            else []
        )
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
                f"hidden={'true' if hidden else 'false'}",
                *security_fields,
                "[ipv4]",
                ipv4,
                "[ipv6]",
                "method=disabled" if ap else "method=auto",
                "",
            ]
        )
        previous = keyfile.read_text() if keyfile.exists() else None
        private_write(keyfile, profile)
        try:
            nm("connection", "load", str(keyfile))
        except subprocess.SubprocessError:
            if previous is None:
                keyfile.unlink(missing_ok=True)
            else:
                private_write(keyfile, previous)
            raise
        return identifier, keyfile, previous

    def hotspot_profile(self):
        return self.profile(
            self.wifi_ssid,
            self.hotspot_password if self.hotspot_security == "personal" else "",
            ap=True,
            security=self.hotspot_security,
        )

    def wifi_name(self, identifier):
        try:
            return (
                nm(
                    "-t",
                    "-e",
                    "no",
                    "-g",
                    "802-11-wireless.ssid",
                    "connection",
                    "show",
                    "uuid",
                    identifier,
                    timeout=4,
                )
                or None
            )
        except subprocess.SubprocessError:
            return None

    def active(self):
        for line in nm(
            "-t", "-f", "UUID,DEVICE", "connection", "show", "--active"
        ).splitlines():
            identifier, _, interface = line.partition(":")
            if interface == self.interface:
                return identifier
        return None

    def internet(self, interface=None):
        if interface and shutil.which("curl"):
            for url in self.probes:
                try:
                    response = subprocess.run(
                        [
                            "curl",
                            "--silent",
                            "--fail",
                            "--noproxy",
                            "*",
                            "--interface",
                            interface,
                            "--max-time",
                            "4",
                            "--max-filesize",
                            "16384",
                            "--write-out",
                            "\n%{http_code}",
                            url,
                        ],
                        capture_output=True,
                        timeout=5,
                        check=True,
                    ).stdout
                except subprocess.SubprocessError:
                    continue
                body, _, code = response.rpartition(b"\n")
                if code == b"204" or (
                    code == b"200"
                    and url.endswith("/cdn-cgi/trace")
                    and body.startswith(b"fl=")
                ):
                    return True
            return False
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
                self.hotspot_security = "personal"
                self.hotspot = self.hotspot_profile()
                nm("connection", "down", "uuid", identifier)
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
        self.active_ssid = None

    def configure_hotspot(self, security, password):
        settings = (self.hotspot_security, self.hotspot_password)
        if security == "open" and not self.portal:
            self.hotspot_issue = "portal_unavailable"
            return
        replacement = password or self.hotspot_password
        if (security, replacement) == settings:
            self.hotspot_issue = None
            return
        active = self.active() == self.hotspot[0]
        self.hotspot_security, self.hotspot_password = security, replacement
        try:
            self.hotspot = self.hotspot_profile()
            if active:
                if self.portal:
                    self.portal.stop()
                nm("connection", "down", "uuid", self.hotspot[0])
                self.activate_hotspot()
            if self.hotspot_security != security:
                raise OSError("Requested hotspot mode unavailable")
        except (OSError, subprocess.SubprocessError):
            self.hotspot_security, self.hotspot_password = settings
            if self.hotspot_security == "open" and not self.portal:
                self.hotspot_security = "personal"
            self.hotspot = self.hotspot_profile()
            if active:
                self.activate_hotspot()
            self.hotspot_issue = "hotspot_change_failed"
            return
        private_write(self.password_file, replacement + "\n")
        private_write(self.security_file, security + "\n")
        self.hotspot_issue = None

    def join(self, ssid, password, priority, security="personal", hidden=False):
        identifier, keyfile, previous = self.profile(
            ssid, password, priority, security=security, hidden=hidden
        )

        def restore():
            if previous is None:
                nm("connection", "delete", "uuid", identifier)
            else:
                private_write(keyfile, previous)
                nm("connection", "load", str(keyfile))

        if self.connect_wifi(identifier, ssid, restore):
            self.remember(identifier, priority)

    def connect_wifi(self, identifier, ssid, restore=None):
        active = self.active()
        self.state = "connecting"
        self.join_issue = None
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
        except subprocess.SubprocessError:
            self.join_issue = "cannot_connect"
        else:
            if not self.internet(self.interface):
                self.join_issue = "no_internet"
        if self.join_issue:
            if restore:
                restore()
            if active == self.hotspot[0]:
                self.activate_hotspot()
                return False
            if active and (active != identifier or restore):
                nm(
                    "connection",
                    "up",
                    "uuid",
                    active,
                    "ifname",
                    self.interface,
                    timeout=35,
                )
            elif active != identifier:
                self.activate_hotspot()
                return False
            self.state = "join_failed"
            self.hotspot_active = False
            return False
        self.online_checks = 1
        self.offline_checks = 0
        self.hotspot_active = False
        self.internet_available = True
        self.state = "online"
        self.active_ssid = ssid
        return True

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
        self.active_ssid = (
            self.wifi_name(active) if active and active != hotspot else None
        )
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
                        self.active_ssid = self.wifi_name(identifier)
                        self.join_issue = None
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
                        self.join_issue = None
                    elif operation == "hotspot":
                        self.configure_hotspot(**request)
                    elif operation == "select":
                        identifier = request["identifier"]
                        self.connect_wifi(identifier, self.wifi_name(identifier))
                    elif self.hotspot_mode == "no_internet":
                        self.join(**request)
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                self.state = "error"
                LOG.warning("network_operation_failed %s", type(error).__name__)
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
                    "hotspot_security": manager.hotspot_security,
                    "hotspot_issue": manager.hotspot_issue,
                    "open_hotspot_available": bool(manager.portal),
                    "active_ssid": manager.active_ssid,
                    "join_issue": manager.join_issue,
                    "internet": manager.internet_available,
                    "portal_active": bool(manager.portal and manager.portal.active),
                }
            )
        elif self.path == "/known":
            networks = []
            for priority, identifier in manager.known():
                ssid = manager.wifi_name(identifier)
                if ssid:
                    networks.append(
                        {
                            "id": identifier,
                            "ssid": ssid,
                            "priority": priority,
                            "active": ssid == manager.active_ssid,
                        }
                    )
            self.reply({"networks": networks})
        elif self.path == "/scan":
            try:
                output = nm(
                    "-t",
                    "-e",
                    "yes",
                    "-f",
                    "SSID,SIGNAL,SECURITY",
                    "device",
                    "wifi",
                    "list",
                    "ifname",
                    manager.interface,
                    "--rescan",
                    "no" if manager.hotspot_active else "auto",
                    timeout=4,
                )
                networks = scan_networks(output)
                self.reply(
                    {
                        "networks": networks,
                        "ssids": sorted({row["ssid"] for row in networks}),
                    }
                )
            except subprocess.SubprocessError:
                self.reply({"error": "scan_unavailable"}, 503)
        else:
            self.reply({}, 404)

    def do_POST(self):
        if self.path not in {"/join", "/policy", "/hotspot", "/select"}:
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
            elif self.path == "/hotspot":
                security, password = body.get("security"), body.get("password", "")
                if security not in HOTSPOT_SECURITY or set(body) - {
                    "security",
                    "password",
                }:
                    raise ValueError
                if not isinstance(password, str) or (
                    password
                    and (
                        security != "personal"
                        or not re.fullmatch(r"[ -~]{8,63}", password)
                    )
                ):
                    raise ValueError
                if security == "open" and not manager.portal:
                    self.reply({"error": "portal_unavailable"}, 409)
                    return
                manager.tasks.put_nowait(
                    ("hotspot", {"security": security, "password": password})
                )
            elif self.path == "/select":
                identifier = body.get("identifier")
                if set(body) != {"identifier"} or not any(
                    row[1] == identifier for row in manager.known()
                ):
                    raise ValueError
                if manager.hotspot_mode == "always":
                    self.reply({"error": "hotspot_radio_reserved"}, 409)
                    return
                manager.tasks.put_nowait(("select", body))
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
