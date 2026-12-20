# Plane in the cluster

[Plane](https://github.com/makeplane/plane) (AGPL-3.0) is the fleet's project/issue tracking: issues, bugs and
tickets per project, boards, cycles. Self-hosted from the official Helm chart so upstream keeps owning the
workload shape; internal use only, which is all AGPL requires (no distribution, no modified-network service
beyond the fleet's own users).

## What is here

| File | What |
|---|---|
| `plane.yaml` | the chart's rendered manifests (25 objects), post-processed: Secrets removed, images digest-pinned, `pullPolicy: Always` → `IfNotPresent` |
| `*.enc.yaml` + `secret-generator.yaml` | the five Secrets the chart renders from values (app keys/URLs, pgdb, rabbitmq, doc-store, live), KSOPS-encrypted for the fleet age key |
| `networkpolicies.yaml` | only the front door's Caddy reaches the user-facing workloads; egress is DNS + the namespace (Plane calls no internet service) |
| `kustomization.yaml` patches | three groups, inline so the targets stay visible: Kyverno resource requests/limits for the four stores and two jobs (the chart omits them), fixed ClusterIPs `.160`–`.164` for web/api/live/space/admin (Caddy proxies by address, never via kube-dns), and the bucket job's pod-template labels — the chart renders that template label-less (unlike the migration job), and the NetworkPolicy selectors need `app.kubernetes.io/name=plane-ce` (plane-data ingress) and `app.name` (plane-jobs egress) |

Bundled data stores (chart defaults, `local-path` storage class like `litellm-db`): postgres 15.7, valkey 8.1,
rabbitmq 3.13, and `pgsty/silo` (the chart's MinIO replacement) for uploads. Versions ride `planeVersion`
(currently v1.5.2; chart plane-ce 1.9.4). The cosmetic `app.kubernetes.io/version: "1.5.1"` label is the chart's
own default and lags `planeVersion` harmlessly.

## Rendering and upgrading

```bash
helm repo add makeplane https://helm.plane.so/
helm pull makeplane/plane-ce --version <chart>
helm template plane plane-ce-<chart>.tgz --namespace plane -f overrides.yaml > rendered.yaml
```

`overrides.yaml` (secrets generated, never committed):

```yaml
planeVersion: v1.5.2
ingress:
  enabled: false            # the front door routes; see Caddyfile @plane
  appHost: plane.nghodki.ai # drives WEB_URL and the CORS default - without it the chart renders
                            # its plane.example.com placeholders and the UI hangs on the first page
                            # (the API answers 200s the browser never sees)
ssl:
  externalTermination: true # the front door terminates TLS, so WEB_URL renders https://
env:
  requireExplicitSecrets: true   # the chart would otherwise fall back to its PUBLISHED sample keys
  secret_key: "$(openssl rand -hex 25)"
  live_server_secret_key: "$(openssl rand -hex 16)"
  pgdb_password: "$(openssl rand -hex 16)"
minio:
  init_image: busybox:1.37       # the chart default is tagless (= latest; disallowed here)
  root_password: "$(openssl rand -hex 20)"
  storageClass: local-path
rabbitmq:
  default_password: "$(openssl rand -hex 16)"   # the chart default is "plane"
  storageClass: local-path
postgres:
  storageClass: local-path
redis:
  storageClass: local-path
worker:
  memoryLimit: 2000Mi       # the chart's 1000Mi is OOMKilled during Celery task preload (exit 137)
  memoryRequest: 512Mi
web:
  nodeSelector: {nghodki.ai/role: gpu}
api:
  nodeSelector: {nghodki.ai/role: gpu}
beatworker:
  nodeSelector: {nghodki.ai/role: gpu}
live:
  nodeSelector: {nghodki.ai/role: gpu}
space:
  nodeSelector: {nghodki.ai/role: gpu}
admin:
  nodeSelector: {nghodki.ai/role: gpu}
```

The seven deployments are pinned to the Sparks: the laptop agent (`omarchy`) proved unable to RECEIVE inbound
pod traffic (2026-12-20 — space/admin landed there and the edge could not reach them; outbound from it worked).
The four statefulsets are deliberately NOT pinned: their `local-path` PVCs are already bound to the nodes where
they first scheduled (both Sparks), and moving a store means migrating its data.

The chart's manifests carry no checksum annotations, so a `plane-app-vars` edit alone rolls nothing — after
changing it, run `kubectl rollout restart deploy -n plane` (the pins above roll the deployments anyway, and
the new pods pick the corrected config up with them).

Post-process the render into `plane.yaml`:

1. **Remove the five `kind: Secret` documents** (they live as the `.enc.yaml` files here). Keep their names and
   keys identical — the workloads reference them via `envFrom`.
2. **Pin every image** to its multi-arch index digest (`repo:tag@sha256:…`). Resolve them from Docker Hub (the
   `artifacts.plane.so` mirror rate-limits anonymous manifest reads hard — 429s from both the office and dgx-1 —
   and is a pull-through of the same `makeplane/*` Hub repos, so the Hub index digests apply; the first Argo sync
   is the pull test. If a pull ever fails on digest mismatch, re-pin to what the mirror actually serves, or switch
   the five plane images to `docker.io/makeplane/…@digest` and add that prefix to `restrict-registries`).
   One-liner per image (needs the repo in the URL, not `library/`):
   `curl -sI -H "Accept: application/vnd.oci.image.index.v1+json,application/vnd.docker.distribution.manifest.list.v2+json" \
     -H "Authorization: Bearer $(curl -s 'https://auth.docker.io/token?service=registry.docker.io&scope=repository:<repo>:pull' | jq -r .token)" \
     https://registry-1.docker.io/v2/<repo>/manifests/<tag> | grep -i docker-content-digest`
3. Normalize bare image names to `docker.io/…` (the chart mixes forms) and set `imagePullPolicy: IfNotPresent`
   (a digest is immutable; `Always` would hammer the registries on every pod start).
4. **Harden every workload**: `seccompProfile: RuntimeDefault` at pod level and `allowPrivilegeEscalation: false`
   on every container, init ones included. The chart exposes no securityContext values, and without an explicit
   context Trivy's KSV-0118 (HIGH) fires on all thirteen workloads. Verified with the scanner: those two fields
   alone clear KSV-0118. (All eleven images default to root per their config blobs; moving to `runAsNonRoot` is
   future work — the stores' entrypoints drop to their service user internally, and the app images are untested
   non-root.)

   The scanner additionally wants `readOnlyRootFilesystem: true` on every container (KSV-0014): the chart exposes
   no writable mounts for what the workloads need at runtime (postgres' socket directory, Erlang's `/tmp`,
   Django's `__pycache__`), so that one is a scoped, expiring `.trivyignore.yaml` entry instead — the real fix is
   upstream chart support or the non-root migration above. **Scan with the version pr-checks pins** (the env's
   `TRIVY_IMAGE` tag): the rule evaluation differs across trivy versions, and a newer local trivy can report clean
   what CI fails.

The committed file also carries a provenance header and a file-level `# yamllint disable` (the chart's rendered
indentation and trailing spaces are its own) — keep both across re-renders.

Then re-run the digest/label/clusterIP/resource checks (`kubectl kustomize` + the CI scripts) — the patches
target object names; if an upgrade renames one, kustomize fails loudly, which is the point.

## Secrets and rotation

`SECRET_KEY` and `LIVE_SERVER_SECRET_KEY` (in `plane-app-secrets`) are generated once, here, and must stay put:
`SECRET_KEY` derives the key that encrypts Plane's instance-config rows (SMTP password, OAuth client secrets) —
rotating it makes those undecryptable. The store passwords ride inside `DATABASE_URL`/`AMQP_URL` in the same
secret plus `plane-pgdb-secrets`/`plane-rabbitmq-secrets`; rotate those three together (update the stores'
credentials in their own statefulsets' env or via a fresh secret, then the URLs). The age key decrypts all of it:
`runbooks/age-key.md`.

## Front door

`plane.nghodki.ai`, `session_check admins` (signed in at the door, then Plane's own login — Plane CE has no SSO,
so expect both), routes mirroring the chart's ingress: `/`, `/static/` → web `.160:3000`; `/api`, `/auth` → api
`.161:8000`; `/live/` → live `.162:3000`; `/spaces` → space `.163:3000`; `/god-mode` → admin `.164:3000`.
The bare `/god-mode` and `/spaces` are 308-redirected to their trailing-slash forms first: upstream
[makeplane/plane#9068](https://github.com/makeplane/plane/issues/9068) — the SPAs serve a shell but never
render the route without the slash, and Plane's own links (the register button → `/god-mode`) omit it.
WebSockets pass through Caddy's reverse_proxy untouched. Adding family access = the group argument in the
Caddyfile (currently `admins` only) + the Pocket ID group membership.

## Backups and ops

- Postgres: the chart's bundled store — back it up like the other cluster data (a `pg_dump` job mirroring
  `litellm-db`'s pattern is a reasonable follow-up; not wired yet).
- Uploads (silo): `local-path` PVC on whichever node the statefulset lands; included in host-level restic scope
  only if the kubelet root is backed up — check `runbooks/backup.md` coverage before trusting it.
- First login: Plane creates its admin from the first registered user (signup) or the bootstrap email env —
  see the chart README; registration is open until the first admin exists, so do this right after the first sync.
- Health: gatus checks the door's 302 (signed out) like the other front-door services.