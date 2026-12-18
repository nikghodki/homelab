# 0016: Plane for fleet issue and project tracking

- Date: 2026-12-18
- Status: decided

## Context

The fleet's work — homelab changes, the open-source snapshot, DGXMM, research runs — is tracked in PRs, chat
notes and people's heads. There is no per-project place for issues, bugs and tickets, and nothing that ties an
operational finding (a scan advisory, a failed backup, a CI failure) to a tracked item.

## Decision

Self-host [Plane](https://github.com/makeplane/plane) (AGPL-3.0) in the cluster (`cluster/apps/plane`),
rendered from the official Helm chart and digest-pinned like every other app. One project per workstream;
issues with labels (bug, feature, chore, security) and states; the Plane API (token in SOPS) lets scripts and
the ops agent file issues, so findings become tickets without anyone remembering. Front door:
`plane.nghodki.ai`, edge-auth `admins` then Plane's own login (CE has no SSO — both logins are the cost).
Bundled postgres/valkey/rabbitmq/silo statefulsets on `local-path`, KSOPS-encrypted secrets, NetworkPolicy:
only the door's Caddy reaches the app; egress is DNS plus the namespace.

## Alternatives considered

- GitHub Issues on the private repos: zero new infrastructure, but no boards or cycles per workstream, no
  place for non-repo work (research, ops findings), and fleet tracking stays split across repos.
- Taiga / Vikunjs / WeKan: smaller projects, thinner APIs and less certain maintenance than Plane.
- Managed SaaS (Linear, Jira): the fleet's operational data would leave the homelab.

## Consequences

- A new stateful workload: backup obligation (a `pg_dump` job is planned; uploads on `local-path` until
  covered by `runbooks/backup.md`).
- AGPL-3.0: fine for internal use (no distribution); the repo stays Apache-2.0 and Plane stays a separate
  deployment — nothing links against it.
- Two logins (the door, then Plane) until CE grows SSO.
- Upgrades are a re-render procedure (`cluster/apps/plane/README.md`), not a values bump.