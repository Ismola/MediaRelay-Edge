import http.server
import ipaddress
import subprocess
import threading

ADDRESS = "192.168.50.1"
NETWORK = ipaddress.IPv4Network("192.168.50.0/24")


class Redirect(http.server.BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(2)
        super().setup()

    def log_message(self, fmt, *values):
        pass

    def do_GET(self):
        if ipaddress.IPv4Address(self.client_address[0]) not in NETWORK:
            self.send_error(403)
            return
        self.send_response(302)
        self.send_header("Location", self.server.destination)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_HEAD = do_GET


class Portal:
    def __init__(self, interface, port):
        self.interface = interface
        self.destination = f"http://{ADDRESS}:{port}/"
        self.http = None
        self.dns = None

    @property
    def active(self):
        return self.http is not None and self.dns.poll() is None

    def start(self):
        if self.active:
            return
        self.stop()
        server = http.server.HTTPServer((ADDRESS, 80), Redirect)
        server.destination = self.destination
        try:
            dns = subprocess.Popen(
                [
                    "dnsmasq",
                    "--keep-in-foreground",
                    "--conf-file=/dev/null",
                    "--bind-interfaces",
                    f"--interface={self.interface}",
                    f"--listen-address={ADDRESS}",
                    "--except-interface=lo",
                    "--user=nobody",
                    "--group=nogroup",
                    "--no-resolv",
                    "--no-hosts",
                    f"--address=/#/{ADDRESS}",
                    "--dhcp-authoritative",
                    "--dhcp-range=192.168.50.20,192.168.50.199,255.255.255.0,12h",
                    f"--dhcp-option=3,{ADDRESS}",
                    f"--dhcp-option=6,{ADDRESS}",
                    "--leasefile-ro",
                    "--pid-file=/run/mediarelay-network/portal-dnsmasq.pid",
                    "--log-facility=-",
                ]
            )
            try:
                dns.wait(timeout=0.25)
            except subprocess.TimeoutExpired:
                self.dns = dns
            else:
                raise OSError("Captive portal DHCP/DNS failed to start")
        except OSError:
            server.server_close()
            raise
        self.http = server
        threading.Thread(target=server.serve_forever, daemon=True).start()

    def stop(self):
        if self.http is not None:
            self.http.shutdown()
            self.http.server_close()
            self.http = None
        if self.dns is not None:
            if self.dns.poll() is None:
                self.dns.terminate()
                try:
                    self.dns.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    self.dns.kill()
                    self.dns.wait()
            self.dns = None
