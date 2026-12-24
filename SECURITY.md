# Security

Run Edge behind its local firewall and use TLS on shared LANs. A unique local access key authorizes UI and API access. Production Server requires HTTPS at the ingress and uses per-account bearer sessions, scoped per-device credentials, and account-filtered SQL. Tokens and password verifiers are stored as hashes on Server. Use short-lived pairing codes and revoke credentials when decommissioning a device. Serve UI assets locally with a restrictive Content Security Policy. Keep application credentials out of Git and logs.

Treat attached storage as untrusted. Mount folders read-only, skip symlinks, validate destination path components, stream incoming files, retain camera originals, and cap allocation by reserved free space. Mount only the hardware resources assigned to Edge. The network daemon grants fixed operations over a filesystem-protected Unix socket. It never accepts arbitrary commands.

An Edge administrator can configure destinations accessible from that device. Treat local administrators and configured endpoint URLs as trusted. Redirects are disabled to prevent credentials crossing origins. Server never opens device-provided URLs or accepts uploads.

Report vulnerabilities privately through GitHub's private vulnerability reporting when enabled, or contact the repository owner privately.
