# Project NOMAD (offline knowledge server) on dgx-1

[Project NOMAD](https://github.com/Crosstalk-Solutions/project-nomad) Command Center: an offline-first
knowledge/education server (Kiwix library, Kolibri, offline maps, CyberChef, notes, AI chat with RAG).
Installed 2026-12-10 as a **host Docker** stack on dgx-1, not in k3s: the admin orchestrates child apps
through the host's Docker socket, and dgx-1 is aarch64 while the upstream images are amd64-only.

| | |
|---|---|
| What | NOMAD admin (Command Center) + MySQL + Redis; Dozzle for container logs |
| Runs as | Docker compose project `project-nomad` on dgx-1 |
| In Git | nothing (host stack, like DGXMM — the admin image is built on the host, below) |
| Version | `1.35.3` (tag `v1.35.3` of Crosstalk-Solutions/project-nomad); source at `/opt/project-nomad/src` |
| Listens | admin `:8080` on `0.0.0.0` (`https://nomad.nghodki.ai` via the front door; direct on the LAN/tailnet IP), Dozzle `127.0.0.1:9999` only |
| State | `/opt/project-nomad/{storage,mysql,redis}`; secrets in `/opt/project-nomad/.env` (0600, root) |

## Why a local image

The upstream `ghcr.io/crosstalk-solutions/*` images publish **amd64 only**; dgx-1 (a DGX Spark) is
aarch64. So the admin image is built natively on dgx-1 from the release tag
(`project-nomad-admin:<ver>-arm64`, Dockerfile in `/opt/project-nomad/src`); mysql/redis/dozzle come from
the registry (arm64 available). The amd64-only sidecars are omitted: no in-UI self-update
(`sidecar-updater`), no UI disk-usage stats (`disk-collector`). Dozzle stays on loopback — an
unauthenticated log viewer has no business on a shared fleet box.

## Update

```bash
# on dgx-1
cd /opt/project-nomad/src
sudo git fetch --depth 1 origin refs/tags/v<X.Y.Z> && sudo git checkout -q FETCH_HEAD
sudo docker build -t project-nomad-admin:<X.Y.Z>-arm64 --build-arg VERSION=<X.Y.Z> .
# point the admin service's image at the new tag in /opt/project-nomad/compose.yml, then:
sudo docker compose -p project-nomad up -d
```

## Check

```bash
ssh dgx-1 'curl -fsS http://127.0.0.1:8080/api/health'     # {"status":"ok"}
curl -fsS https://nomad.nghodki.ai/api/health               # via the front door (LAN VIP or tailnet)
curl -fsS http://192.168.86.44:8080/api/health              # direct on the LAN
curl -fsS http://100.65.137.82:8080/api/health              # direct on the tailnet
```

## Notes

- First run: the setup wizard at `https://nomad.nghodki.ai` creates the first admin user. NOMAD has its own
  login (AdonisJS Shield), so the edge route is a plain reverse_proxy like `ha.nghodki.ai`, no `signed_in`.
- The AI assistant can use an OpenAI-compatible endpoint instead of downloading an Ollama model: the fleet
  `default` alias at `http://model.nghodki.ai/v1` (runbooks/litellm.md).
- Child apps installed from the Supply Depot run on their own host ports on dgx-1; they are reachable
  directly by IP, and need their own edge route if they should get a domain name.