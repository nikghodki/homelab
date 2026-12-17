# scrub — build the public snapshot

Turns the live repo into the sanitized tree for the public release: copies the
**tracked** files (so untracked local junk can never leak), applies the
placeholder substitutions in `mapping.toml`, deletes out-of-scope and
fleet-private files, strips the lines and whole workflow blocks whose removal
keeps CI and the docs site building, applies the file-scoped prose **rewrites**
(the dedicated robotics docs surface; strict — a rule that stops matching fails
the run, so docs changing upstream can't leave a stale rule behind silently),
copies the public-only **overlay** (below) on top, and then **verifies** the
result:

- `verify.forbidden` / `verify.forbidden_paths` — personal data that must not
  appear. Any hit fails the run (exit 1). This is the privacy contract.
- `verify.warn` — references left dangling by the deletions (CI steps, docs
  prose, inventory). Reported, not fatal; each release works the list down.

## Usage

```bash
python3 scrub/scrub.py --out ~/workspace/homelab-public --force   # output outside the repo
python3 -m pytest scrub/tests/ -q                                  # the tool's own tests
```

Rules apply **in order** — specific before general. The escaped-domain rules
(`\.nghodki\.ai` for regex literals in code, `nghodki\.ai` for awk patterns)
must stay ahead of the plain `nghodki.ai`, and the bare `nghodki` rule last
(it renames `nghodki_routes`, the `nghodki.server` DNS zone, the CA display
name). Binary files are copied verbatim; symlinks are recreated as symlinks.

## Placeholder conventions

| Live | Snapshot |
|---|---|
| operator identity (`nikghodki*`, `nikhil*`) | `alex`, `alex@example.com` |
| family / guest identities | `family1` / `guest1` (`@example.com`) |
| `*.nghodki.ai` | `*.lab.example` (subdomain labels kept) |
| `192.168.86.x` | `192.168.1.x` (last octet preserved) |
| tailnet CGNAT `100.x` | `100.64.0.x`, enumerated per host |
| tailnet name | `tailnet-example` |

Kept as-is: `100.64.0.0/10` and `100.100.100.100` (Tailscale constants),
`10.42/10.43` (k3s defaults), `10.100.136.0/24` (agent/DefenseClaw segment —
RFC1918, no identity), the `.ts.net` shape, device roles (`dgx-1`, `jetson`).

## Deleted, and why

- `robots/`, robotics docs/runbooks, Isaac Sim playbook, all kips files —
  scope is the core AI lab only.
- `secrets/*.enc.yaml`, `cluster/**/*.enc.yaml` — encrypted to the owner's
  age key; a fork cannot decrypt them. The overlay's QUICKSTART and
  `examples/secrets/README.md` replace them with a generate-your-own flow.
  `secrets/README.md` and `.sops.yaml` stay: the age *public* key is public
  by design.
- `**/*.crt` — real hostnames in the SANs. A `pki-bootstrap` script (planned)
  replaces them.
- `decisions/0001/0004/0009/0010` — this account's and this fleet's history.

## Overlay — files that exist only in the public repo

`overlay/` is copied verbatim on top of the scrubbed tree (executable bits
included), after all substitutions. It is the onboarding kit:

| File | What it is |
|---|---|
| `README.md` | the community README (replaces the live one — no single-committer rule) |
| `QUICKSTART.md` | clone-to-GitOps in eight steps, incl. the placeholder-replacement table |
| `examples/` | template inventory, host vars, `.sops.yaml`, and the secrets workflow |
| `tools/bootstrap-argocd.sh` | scripted Argo CD bootstrap (mirrors `runbooks/argocd.md`) |
| `CONTRIBUTING.md`, `SECURITY.md` | community files the live repo doesn't carry |

Overlay files are written placeholder-clean and the verify pass scans them
like everything else. One deliberate exception: the companion link
`github.com/nikghodki/dgxmodelmanager` stays real — the negative lookahead in
the `nikghodki` forbidden rule allows exactly that path and nothing else.

## Known limitations and warn-list triage

The warn list is the tracker. After the docs-reconciliation pass
(2026-12-16):

**Fixed**

- The five robot-test steps in `pr-checks.yml` (strip_block — fails loudly on
  restructure, so a rework can't silently eat the file); robotics/kips/picoclaw
  nav entries and service rows (strips); the dedicated robotics docs surface:
  `agents/picoclaw.md` (deleted), the e-stop section in `overview/flows.md`,
  the sim-experiment paragraph in `services/mlflow.md`, the sim bullet in
  `hosts/dgx-2.md`, the safety-governor cell in `security/index.md`, and the
  four links into the deleted picoclaw page (rewrites). **The snapshot's docs
  site builds `mkdocs --strict` clean** — zero warnings, verified 2026-12-16.

**Expected dangling by design** — do not "fix" these by rewriting; they are
what a new user replaces with their own:

- `*.enc.yaml` / `*.crt` references (≈480 hits): manifests, scripts and docs
  point at the secret files and certificates the fork creates per QUICKSTART
  and `examples/secrets/README.md`. The files are deleted; the references are
  the contract of what to create.
- Owner-branded CI fixtures (`check-kubernetes.sh`, `edge-zone`, open-webui
  overlay): substitutions keep them internally consistent (fixture registry,
  Kyverno allow-list and signature identity all move together; edge-zone
  compares the substituted zone files against each other). Proof = the fresh
  repo's first CI run at publication.

**Worklist** — harmless to the build; clean up when touching the area:

- `isaac` (≈189): Isaac Sim service entries in the edge config (Caddyfile,
  CoreDNS zones, names.txt, gatus) and trivyignore CVE text. Functionally
  consistent; removal is multi-file surgery — decide at publication whether
  the public fleet keeps an Isaac entry at all.
- `robots/` (≈70): CI comments, the robotics section of `docs/architecture.md`,
  inventory group comments, NATS robot subjects. Honest fleet architecture
  documentation; the QUICKSTART's "what still needs adapting" covers it.
- Deleted-runbook / deleted-decision references (≈99): mostly
  `docs/project-plan.md` (the dated status board — it needs a refresh pass
  regardless; it froze at 2026-11-16) and prose in `docs/`.
- `hosts/inventory.yml` is still fleet-shaped; `examples/inventory.yml`
  (overlay) is the copy-and-adapt starting point.
- `.gitleaksignore` carries commit hashes from this repo's history (stale in
  the snapshot, harmless to PR checks). The false positive it documents
  (`defenseclaw-jetson-judge` in the ops-agent replay fixture) may trip the
  snapshot's nightly full-history gitleaks; resolve at publication by renaming
  the alias in the new repo (coordinate with the test expectations) or with a
  fingerprint-based ignore.

## Release procedure

1. `python3 scrub/scrub.py --out <fresh dir> --force` — must end with
   `verify: clean`.
2. Prove the docs build from the output (the strict build is the link/nav
   oracle):
   ```bash
   pip install -r <fresh dir>/docs-site/requirements-docs.txt
   cd <fresh dir> && mkdocs build --strict -f docs-site/mkdocs.yml -d /tmp/site
   ```
3. Review the warnings list against the triage above; fix the mapping (add a
   rule) rather than hand-editing the output. Never hand-edit: the next
   release would lose it.
4. In the public repo: replace the tree, one initial commit (no history —
   this repo's history carries the pre-scrub values), push.
5. Re-run at every release; the mapping is the only thing that evolves.