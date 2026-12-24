# MediaRelay — Distributed media delivery

Edge is an offline-capable Linux data plane. It imports from read-only folders and PTP cameras, writes a local SHA-256 content store and SQLite catalog, and sends each asset directly to independently configured destinations. A separate Server holds accounts, device identity, desired configuration and aggregate telemetry in PostgreSQL. Edge keeps operating during a Server outage.

```mermaid
flowchart LR
  Camera[PTP cameras] --> Edge
  Media[Read-only media folders] --> Edge
  subgraph Device[Linux device]
    Edge --> Catalog[(SQLite and local files)]
    Edge --> Socket[Unix socket]
    Socket --> NetworkManager
  end
  Edge -->|Push and verify| OpenCloud
  Edge -->|Push and verify| Immich
  Edge -->|Outbound HTTPS and WSS| Server
  Server --> PostgreSQL
```

```mermaid
flowchart LR
  GitHub --> Actions --> GHCR
  GHCR -->|Manual update to a chosen version| Compose[Docker Compose] --> Edge
  GHCR --> Updater[Argo CD Image Updater] --> GitOps --> ArgoCD --> Server
  Client --> Tunnel[Cloudflare Tunnel] --> Traefik --> Server
  Server --> PostgreSQL[(Existing PostgreSQL)]
```

## Infrastructure audit

Homelab's ApplicationSet watches `gitops/apps/*` on its default branch, creates namespaces and reconciles automatically. Image Updater v1.2.2 uses a Git credential Secret and writes digests back to Kustomize. Traefik uses Gateway API HTTPRoutes. Cloudflare Tunnel receives its configuration externally. The PostgreSQL StatefulSet declares 17-alpine and Longhorn storage; provision a dedicated database and login role, inject runtime credentials through a namespaced Secret and run migrations as an Argo hook. The Longhorn policy is distinct from a logical database dump, so check both recovery paths with the operator before relying on backups.

The existing Docker host runs Portainer-managed Compose, with bind mounts under a configurable per-service root. OpenCloud and Immich use rolling image tags there, so the exact installed versions require runtime verification. Copy the specific WebDAV URL from OpenCloud's space information and use a scoped app token. Immich uses its upload API and an asset checksum. The ARM64 test Pi runs Edge with Docker Compose and NetworkManager. Its container starts on reboot using the installed image version. The operator chooses and applies a version manually. Physical validation on the Pi covered Nikon D3000 JPEG and NEF import, local hotspot access and a verified OpenCloud upload.

## Initial hardware acceptance

Start with read-only checks and record a baseline for CPU, RAM and free space. Populate a read-only test folder, import a known JPEG and compare hashes after a container restart. Then verify Nikon PTP enumeration, JPEG/NEF, new captures, USB reconnect and retention of originals. Test Ethernet loss and local AP on the assigned radio with a separate administrative path, then validate wrong credentials, STA connection, hotspot recovery and the iPhone. Repeat an upload across outage and restart against dedicated test destinations.
