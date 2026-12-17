# Quickstart

From an empty cluster to a synced, GitOps-managed AI lab: a model gateway,
observability, backups and the security policies, applied from Git. Expect an
afternoon if the machines are already on your desk.

When you're done you'll have:

- a k3s cluster whose everything comes from this repo (Argo CD, ~3 min after merge)
- an OpenAI-compatible model gateway at `model.<your-domain>` with per-key budgets
- metrics (VictoriaMetrics), logs (Loki), traces (Tempo), dashboards (Grafana),
  alerting (vmalert + Gatus/ntfy) and restic backups
- Kyverno admission, DefenseClaw scanning and SOPS-encrypted secrets

## What you need

- One or more Linux machines (the Ansible roles target Debian/Ubuntu-family).
  Three is the sweet spot: one control-plane + gateway node, one for
  observability/backups, one for agents or a GPU. One machine works too — drop
  the high-availability pieces (the edge front door wants two nodes with a VIP).
- A GPU is only needed for local model serving. The gateway works with any
  OpenAI-compatible endpoint, hosted or local.
- A GitHub account for the repo (it can be public — see step 3).
- On the first machine: `kubectl`, `helm`, `sops`, `age`.
- Optional: Tailscale (remote access, tailnet DNS), a domain you control.

## 1. Create your repo

Push this repo to GitHub (or create an empty repo and push this tree as the
first commit). Note the URL; step 6 needs it. A public repo is fine: everything
sensitive is SOPS-encrypted for your own age key.

## 2. Replace the placeholders

The snapshot scrubbed the original fleet's identities. Replace them with yours
before deploying — search for each token and adapt:

| Placeholder | Replace with | Notes |
|---|---|---|
| `alex`, `alex@example.com` | you | appears in hostnames, users, docs, ACLs |
| `you@`, `family@`, `guest@example.com` | your people | the tailnet ACL example, `policies/tailscale/policy.hujson` — or delete the ACL if you don't use Tailscale |
| `lab.example`, `*.lab.example` | your domain | CoreDNS zones, Caddy routes, cert names |
| `192.168.1.x` | your LAN | last octet keeps hosts distinct (`.11`/`.12` are the VIPs) |
| `100.64.0.x`, `tailnet-example` | your tailnet | Tailscale ACL and edge configs |
| `ghcr.io/alex`, `github.com/alex` | your registry/repo | `policies/kyverno/verify-images.yaml` and `.github/scripts/image-spec.sh` must agree with each other |
| `tailnet-example`, `alex-dgx-2` style hostnames | your node names | inventory, host_vars, docs |

A few search-and-replace starting points (GNU sed; on macOS use `sed -i ''`):

```bash
grep -rl "lab\.example"  --exclude-dir=.git . | xargs sed -i 's/lab\.example/your-domain.example/g'
grep -rl "192\.168\.1\." --exclude-dir=.git . | xargs sed -i 's/192\.168\.1\./192.168.50./g'
grep -rl "alex"          --exclude-dir=.git . | xargs sed -i 's/\balex\b/your-user/g'
```

Then eyeball the results: `alex` also appears inside hostnames (`alex-jetson`)
and registry paths, which the word-boundary form above won't catch.

## 3. Your age key and secrets

```bash
age-keygen -o ~/.config/sops/age/keys.txt   # prints your public key (age1...)
```

1. Copy `examples/sops.yaml` to `.sops.yaml` (repo root) and paste your public
   key into both creation rules.
2. The private key never goes in this repo, and never goes to GitHub. Back it
   up offline — `runbooks/age-key.md` covers storage, restore and rotation.
3. Create your own encrypted secrets per `examples/secrets/README.md`. The
   snapshot ships without the original fleet's encrypted files (they're sealed
   for a key you don't have — by design).

## 4. Describe your machines

- `cp examples/inventory.yml hosts/inventory.yml`, then edit hostnames, IPs,
  users and group memberships. Comments in the file explain what each group
  drives; the original fleet's `hosts/inventory.yml` (before scrubbing) and
  `hosts/README.md` show the full shape.
- `cp examples/host_vars/node-1.yml hosts/host_vars/node-1.yml` and fill in
  the k3s and backup variables for your control node.
- Check `hosts/group_vars/all.yml` for fleet-wide variables (for example
  `observe_host`, which hosts point their telemetry at) and adjust them to
  your inventory.

## 5. Install k3s on the first node

```bash
curl -sfL https://get.k3s.io | sh -s - server --write-kubeconfig-mode 644
mkdir -p ~/.kube
sudo cp /etc/rancher/k3s/k3s.yaml ~/.kube/config && sudo chown "$USER" ~/.kube/config
export KUBECONFIG=~/.kube/config
```

Join further nodes with the token from `/var/lib/rancher/k3s/server/node-token`
(`k3s-agent` on the joining node). `runbooks/k3s.md` documents the original
fleet's topology (etcd placement, Wi-Fi members, memory guards) — good reading,
but it assumes two Sparks and a Jetson; adapt, don't copy.

## 6. Bootstrap Argo CD

```bash
REPO_URL=https://github.com/YOU/homelab.git ./tools/bootstrap-argocd.sh
```

The script (it mirrors `runbooks/argocd.md` "Bootstrap") creates the namespace,
installs your age key as `argocd/sops-age` (the repo-server needs it to decrypt
`cluster/`), installs Argo CD with the repo's own values, applies the root
app, and then hands the release over to Git. For a private repo, pass
`REPO_TOKEN=...` (a PAT) or `REPO_SSH_KEY=/path/to/deploy_key`.

From here the cluster is GitOps: merge to `main`, Argo CD syncs within about
three minutes. Never patch a cluster by hand — selfHeal reverts it.

## 7. Bring up models

Two options:

- **DGXMM** — the model manager the docs here reference
  ([github.com/nikghodki/dgxmodelmanager](https://github.com/nikghodki/dgxmodelmanager)):
  placement planning against the memory budget, on-demand vLLM/llama.cpp
  serving, automatic registration into LiteLLM. One-command install on a GPU
  node; separate repo by design.
- **Anything OpenAI-compatible** — vLLM, Ollama, or a hosted endpoint. Point
  LiteLLM at it; `runbooks/litellm.md` covers keys, routes and rotation.

## 8. Verify

```bash
kubectl get applications -n argocd        # everything Synced / Healthy within minutes
kubectl get pods -A | grep -v Running     # expect a few transient Jobs
```

Then hit the gateway (`https://model.<your-domain>/v1/models` with a key from
`secrets/litellm.enc.yaml`) and build the docs site to check the links:

```bash
pip install -r docs-site/requirements-docs.txt
mkdocs build --strict -f docs-site/mkdocs.yml -d /tmp/site
```

## What still needs adapting (honestly)

- The edge front door (`cluster/platform/edge`: kube-vip, CoreDNS, Caddy)
  assumes two or more nodes, VIPs and a domain you control. Single-node labs
  should leave that Application out (see `cluster/README.md`).
- CI inherits the original fleet's checks. Some scans reference fixtures or
  components that aren't in the snapshot, and the docs site has a handful of
  dead links to out-of-scope pages; expect those specific checks to be red
  until you prune them. The cluster path above works regardless.
- Runbooks and docs describe the original fleet's shape (named nodes, its
  domain). They're accurate as references; treat host-specific values as
  examples.

## Where to go next

- `docs-site/content/docs/` — every host, service, network path and runbook,
  with status and known differences from the live state
- `runbooks/` — operations; start with `litellm.md`, `argocd.md`, `age-key.md`
- `decisions/` — why things are the way they are (D1–D27 in `docs/design.md`)
- `docs/architecture.md` — components, network, the model/tool/agent planes