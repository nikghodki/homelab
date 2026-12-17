# scrub — build the public snapshot

Turns the live repo into the sanitized tree for the public release: copies the
**tracked** files (so untracked local junk can never leak), applies the
placeholder substitutions in `mapping.toml`, deletes out-of-scope and
fleet-private files, strips the lines whose removal keeps the docs site
building, and then **verifies** the result:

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
  age key; a fork cannot decrypt them. The quickstart (planned) replaces them
  with a generate-your-own flow. `secrets/README.md` and `.sops.yaml` stay:
  the age *public* key is public by design.
- `**/*.crt` — real hostnames in the SANs. A `pki-bootstrap` script (planned)
  replaces them.
- `decisions/0001/0004/0009/0010` — this account's and this fleet's history.

## Known limitations (v1 — work these down per release)

The warn list is the tracker. The big known items:

1. **CI**: `pr-checks.yml` still has five robot-test steps pointing at the
   deleted `robots/` tree, and `check-kubernetes.sh`/`edge-zone`/overlay
   checks carry owner-branded fixtures. The public repo's CI needs a rework
   pass (onboarding phase), not line surgery here.
2. **Docs prose**: robotics/kips/Isaac mentions inside `docs/`,
   `docs-site/content/docs/{agents,hosts,overview,security}` and the runbooks
   are inline sentences — stripping lines would mangle them. They need the
   docs-reconciliation pass. mkdocs nav/links to deleted pages are stripped
   where they are standalone lines; a few inline links remain and will fail
   `mkdocs --strict` until the prose pass.
3. **Inventory**: `hosts/inventory.yml` is still fleet-shaped (five named
   hosts). The `examples/` inventory is an onboarding-phase deliverable.
4. `.gitleaksignore` carries commit hashes from this repo's history; the
   snapshot has no history, and the one false positive it documents
   (`defenseclaw-jetson-judge` in ops-agent replay fixtures) should be
   re-checked or renamed there.
5. Owner-branded checks (`open-webui` "Ask Me" overlay, `edge-zone` against
   the real zone files) need genericizing for the public repo.

## Release procedure

1. `python3 scrub/scrub.py --out <fresh dir> --force` — must end with
   `verify: clean`.
2. Review the warnings list; fix the mapping (add a rule) rather than
   hand-editing the output. Never hand-edit: the next release would lose it.
3. In the public repo: replace the tree, one initial commit (no history —
   this repo's history carries the pre-scrub values), push.
4. Re-run at every release; the mapping is the only thing that evolves.