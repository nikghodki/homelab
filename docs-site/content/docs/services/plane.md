---
title: "Plane"
description: "Project and issue tracking for the fleet: issues, bugs and tickets per project, self-hosted from the official Helm chart behind the front door."
---

| | |
|---|---|
| Purpose | Tracking the fleet's work: issues, bugs and tickets per project, boards and cycles (decision 0016) |
| URL | `plane.nghodki.ai` — signed in at the front door (`admins`), then Plane's own login (CE has no SSO, so expect both) |
| Deployed by | Argo CD (`plane`), rendered from the official Helm chart: `cluster/apps/plane/`, upgrade procedure in its README |
| Storage | Bundled statefulsets on `local-path`: postgres 15.7, valkey 8.1, rabbitmq 3.13, silo (uploads) |
| Health check | Gatus `plane.nghodki.ai` (the door's 302 when signed out, like the other signed-in routes) |
| License | AGPL-3.0 (upstream); internal use only, which is all it requires |

## How it fits

Plane is the fleet's issue tracker: one project per workstream, issues with priorities and labels for
bugs, features and chores, boards for status. The workloads are upstream's — the chart owns their shape, and
the repo post-processes the render (digest-pinned images, securityContext hardening) and layers the fleet's
conventions on top with kustomize (resource limits, fixed ClusterIPs `.160`–`.164`, KSOPS-encrypted secrets).
The network boundary is the repo's: only the front door's Caddy may reach the user-facing services, and
egress is DNS plus the namespace — Plane calls no internet service.

## First run and operations

- Right after the first sync, create the admin account: registration is open until the first admin exists.
- `SECRET_KEY` (in `plane-app-secrets`) encrypts Plane's instance-config rows — do not rotate it casually;
  `cluster/apps/plane/README.md` has the secrets map and what rotates together.
- Postgres backup: a `pg_dump` job mirroring `litellm-db`'s pattern is a planned follow-up. Until then the
  database and the uploads live on `local-path` PVCs — check `runbooks/backup.md` coverage before trusting them.
- Upgrades are a re-render procedure (chart bump, digest re-pin, checks), not a values bump — the app README
  has the exact commands.
- The tracking itself: projects per workstream, and the Plane API (token to be stored in SOPS) so scans,
  failed backups and CI findings can be filed as issues without anyone remembering.