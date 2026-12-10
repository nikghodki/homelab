# Project NOMAD (offline knowledge server) on dgx-1

[Project NOMAD](https://github.com/Crosstalk-Solutions/project-nomad) Command Center: an offline-first
knowledge/education server (Kiwix library, Kolibri, offline maps, CyberChef, notes, AI chat with RAG).
Installed 2026-12-10 as a **host Docker** stack on dgx-1, not in k3s: the admin orchestrates child apps
through the host's Docker socket, and dgx-1 is aarch64 while the upstream images are amd64-only.

| | |
|---|---|
| What | NOMAD admin (Command Center) + MySQL + Redis; Dozzle for container logs; a Caddy **token gate** in front of admin |
| Runs as | Docker compose project `project-nomad` on dgx-1 |
| In Git | nothing (host stack, like DGXMM — the admin image is built on the host, below) |
| Version | `1.35.3` (tag `v1.35.3` of Crosstalk-Solutions/project-nomad); source at `/opt/project-nomad/src` |
| Sign-in | front door (edge-auth / Pocket ID, `admins`): NOMAD has no login of its own, so the route is `import signed_in` ([sign-in.md](sign-in.md)) |
| Listens | gate `192.168.86.44:8080` (dgx-1's LAN IP only; admin is published nowhere — the gate reaches it over the compose network), Dozzle `127.0.0.1:9999` only |
| State | `/opt/project-nomad/{storage,mysql,redis}`; secrets in `/opt/project-nomad/.env` (0600, root); the gate's Caddyfile at `/opt/project-nomad/gate/Caddyfile` (0600, uid 65532 — it holds the edge origin token) |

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
# on dgx-1 (the gate is bound to the LAN IP, not loopback):
ssh dgx-1 'curl -s -o /dev/null -w "%{http_code}\n" http://192.168.86.44:8080/'                 # 403 "Use https://nomad.nghodki.ai"
ssh dgx-1 'sudo docker exec nomad_admin curl -fsS http://localhost:8080/api/health'              # {"status":"ok"} (inside the compose network)
# from any client:
curl -s -o /dev/null -w "%{http_code}\n" https://nomad.nghodki.ai/   # 302 to id.nghodki.ai when signed out; 200 after Pocket ID sign-in
```

The gate refuses anything without the front door's `X-Edge-Origin` token (403), so direct LAN/tailnet access
to `:8080` is intentionally gone — NOMAD is only reachable through the signed-in front door.

## Notes

- NOMAD has **no login of its own** (no auth middleware; AdonisJS Shield here is CSRF only), which is why it
  uses the front-door sign-in like ops/docs/status/mlflow rather than an app-level OIDC client like DGXMM.
  Signed-out browsers get a 302 to `https://id.nghodki.ai/authorize?...client_id=edge-auth...`; the edge-auth
  client admits only `admins`.
- The gate follows [sign-in.md](sign-in.md) "Apps without their own login": a Caddy site on the host's LAN IP
  checking `X-Edge-Origin` (the token Ansible keeps as `console_secrets.edge_origin_token`; here it was rendered
  from the live `edge/edge-auth` Secret's `origin-token` key), stripping the header, and proxying to admin.
  No access log on the gate (it would record the token).
- First run: after Pocket ID sign-in, the setup wizard at `https://nomad.nghodki.ai` walks through content setup.
- The AI assistant can use an OpenAI-compatible endpoint instead of downloading an Ollama model: the fleet
  `default` alias at `http://model.nghodki.ai/v1` (runbooks/litellm.md).
- Child apps installed from the Supply Depot run on their own host ports on dgx-1; they are reachable
  directly by IP, and need their own edge route (and gate, if they have no login) if they should get a domain name.