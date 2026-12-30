# Mattermost (Team Edition) on dgx-1

Slack-alternative team chat, installed 2026-12-29 as a **host Docker** stack on dgx-1 (not in k3s, like
[Project NOMAD](nomad.md)): upstream publishes the server image (`mattermost/mattermost-team-edition`) **amd64 only**,
and the TurnKey appliance (`turnkeylinux-apps/mattermost`) is also amd64-only (ISO + Proxmox template). But the
upstream **release tarball ships a native aarch64 binary**, verified on dgx-1 before the install
(`ELF 64-bit LSB executable, ARM aarch64, statically linked, Go`).

| | |
|---|---|
| What | Mattermost 11.7.18 (Team Edition, free) + PostgreSQL 16 + a Caddy **token gate** in front |
| Runs as | Docker compose project `mattermost` on dgx-1 (`/opt/mattermost/compose.yml`) |
| In Git | nothing (host stack, like DGXMM) — the stack files live on dgx-1 only |
| Version | `11.7.18`; image `mattermost-local:<ver>-arm64` built on dgx-1 from the release tarball (`Dockerfile`) |
| Sign-in | front door (edge-auth / Pocket ID, `admins`) — [sign-in.md](sign-in.md). Mattermost has its own login too; the door is a second gate, and the gate refuses direct access |
| Listens | gate `192.168.86.44:8082` (dgx-1's LAN IP only); Mattermost `:8065` and Postgres `:5432` are compose-network only |
| State | `/opt/mattermost/{data,pgdata}` + volume `mattermost_mmdata` (filestore); secrets in `/opt/mattermost/.env` (0600, root) |
| URL | `https://mattermost.nghodki.ai` |

## Why a local image

The official image is amd64-only, so the local image is built from the arm64 release tarball
(`https://releases.mattermost.com/<ver>/mattermost-team-<ver>-linux-arm64.tar.gz`, `Dockerfile` in
`/opt/mattermost`). Postgres is `postgres:16-alpine` (arm64 available). The tarball includes `bin/mmctl` for
admin tasks.

## First run

The first browser visit to `https://mattermost.nghodki.ai` (after Pocket ID sign-in) shows the Mattermost
setup wizard: create the first admin user (username, email, password) and the first team. No Mattermost
account is created until then — there are no default credentials.

## Update

```bash
# on dgx-1
cd /opt/mattermost
sudo sed -i 's/MM_VERSION=.*/MM_VERSION=<X.Y.Z>/' .env   # compose build arg reads ${MM_VERSION:-11.7.18}
sudo docker compose up -d --build mattermost
```

Back up Postgres first (`pg_dump` via `docker exec mattermost-postgres-1`) and check the
[Mattermost upgrade docs](https://docs.mattermost.com/onboard/upgrade-guide.html) for supported paths.
The image rebuild pulls the new tarball; the compose-network data (`data/`, `pgdata/`, `mattermost_mmdata`)
is untouched. The gate and Postgres don't change.

## Check

```bash
# on dgx-1:
ssh dgx-1 'curl -s -o /dev/null -w "%{http_code}\n" http://192.168.86.44:8082/'  # 403 "Use https://mattermost.nghodki.ai"
ssh dgx-1 'sudo docker compose -f /opt/mattermost/compose.yml ps'                # all three Up
# from any client:
curl -s -o /dev/null -w "%{http_code}\n" https://mattermost.nghodki.ai/   # 302 to id.nghodki.ai when signed out; 200 after Pocket ID sign-in
```

## Notes

- Mattermost listens on `:8065` inside the compose network; the gate proxies only with the front door's
  `X-Edge-Origin` token (from the live `edge/edge-auth` Secret, like NOMAD's gate). No access log on the
  gate (it would record the token). The gate's Caddyfile is `0600`, owned by uid 65532.
- **Config is on the mounted file, not env.** `config.json` lives at `/opt/mattermost/data/config/config.json`
  (bind-mounted to `/mm/config/config.json`), owned by uid 1001. Mattermost 11.7.18 does **not** apply the
  `MM_<SECTION>_<SETTING>` env overrides for settings that are already in the file (only the datasource and a
  few others are read at first boot); edit the file and `docker compose restart mattermost` instead. The
  compose `environment:` block still carries `MM_SQLSETTINGS_DATASOURCE` (the one override that works) plus the
  homelab CA trust and the filestore path.
- **OIDC SSO (Pocket ID) is Enterprise-only in this build.** The open-source Team Edition registers only the
  GitLab OAuth provider (`getSSOProvider` → `einterfaces.GetOAuthProvider("openid")` returns nil), so
  `/oauth/openid/login` answers 501 "Openid SSO through OAuth 2.0 not available on this server" even with
  `OpenIdSettings.Enable: true`. The Pocket ID client (`mattermost`, [PR #286](https://github.com/nikghodki/homelab/pull/286),
  secret `oidc_mattermost_secret` in SOPS) is registered and ready for an Enterprise license; until then
  sign-in is the front door (Pocket ID passkey) + Mattermost's own local login.
- **OAuth 2.0 as a service provider works** (`EnableOAuthServiceProvider: true`): the `homelab` OAuth app
  (client `homelab`, callback `https://ops.nghodki.ai`) is for homelab tools to authenticate *against*
  Mattermost. Its id/secret are in `/tmp/mm-integration.json` on dgx-1 (0600) — move them to SOPS if a tool
  needs them long-term.
- **Alerts land in #alerts.** An incoming webhook (`Fleet alerts`, channel `#alerts`) posts Alertmanager/Gatus/
  Argo CD messages; the URL is `mattermost_alerts_webhook_url` in `secrets/observe.enc.yaml`, wired into the
  Alertmanager `mattermost` receiver ([PR #290](https://github.com/nikghodki/homelab/pull/290), playbook var
  [PR #293](https://github.com/nikghodki/homelab/pull/293)). Gatus checks the door (302) and the gate (403)
  ([PR #290](https://github.com/nikghodki/homelab/pull/290)).
- **Hardening applied** (in `config.json`): signup off (`EmailSettings.EnableSignUpWithEmail: false`), user/
  team creation off (`TeamSettings.EnableUserCreation/EnableTeamCreation/EnableOpenServer: false`), password
  policy (14 chars, upper/lower/number/symbol), rate limit (10/s, 120/min), file uploads 100 MB,
  `EnableUserAccessTokens: true` (needed for the API automation token). The admin PAT is minted into the
  `useraccesstokens` table (description `automation`).
- **Metrics port 8067 serves only pprof on Team Edition** — the `/metrics` Prometheus handler is registered by
  the enterprise metrics package, so `:8067/metrics` is 404 (the port itself is up for pprof). Don't scrape it
  until an Enterprise license is in.
- File uploads go to the `mattermost_mmdata` volume (`/mm/data/filestore`); plugins dir is
  `/opt/mattermost/plugins` (the image needs `WORKDIR /opt/mattermost` — the relative `./plugins` and
  `./client/plugins` paths resolve against the working directory, which is `/` without it).
- SMTP is not configured (the `unable to connect to the SMTP server` error at startup is harmless for now).
  Password-reset emails need an SMTP server; set it in System Console → Outgoing Email when needed.
- WebSocket chat goes through the gate's `flush_interval -1` (no buffering) — same as any other reverse
  proxy for Mattermost.
