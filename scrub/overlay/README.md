# homelab

I run an AI lab at home: two DGX Sparks, a Jetson Orin, a Raspberry Pi and an
x86 laptop, under a k3s cluster that GitOps runs. Models get served on demand
behind an OpenAI-compatible gateway, every agent prompt passes a security
guardrail, and the fleet is observed and backed up like production. This repo
is that lab, sanitized for cloning: identities, addresses and fleet-private
files are replaced or removed, and everything else is the working pattern —
every piece of it runs somewhere real.

Nothing here is configured by hand. A merged pull request is the only way
anything changes: CI gates it, Argo CD and Ansible apply it from inside the
network, and GitHub never gets access into the fleet.

```mermaid
flowchart TB
  U(["you · your phone · your coding agents"])

  subgraph FRONT["front door, k3s on both Sparks"]
    VIP["kube-vip · CoreDNS · Caddy<br/>*.lab.example behind edge-auth (Pocket ID)"]
  end

  subgraph K3S["k3s cluster: 3 servers (2 Sparks + Jetson) + agent node"]
    LL["LiteLLM gateway<br/>per-key budgets, DefenseClaw guardrail on every prompt"]
    WEB["Open WebUI"]
    ARGO["Argo CD · Kyverno<br/>the only way in is a merged pull request"]
  end

  subgraph MODELS["model plane: DGXMM serves on demand across both Sparks"]
    ENG["vLLM · llama.cpp · Basalt engines<br/>registered into LiteLLM dynamically"]
  end

  subgraph OBS["observability plane"]
    STACK["VictoriaMetrics · Loki · Tempo · Grafana<br/>vmalert rules · Gatus + ntfy uptime"]
  end

  subgraph HOSTS["the rest of the fleet"]
    JET["Jetson Orin<br/>Hermes agent · Home Assistant · LiveKit"]
    LAP["x86 laptop<br/>docs site · alerting · always on"]
    PI["Raspberry Pi<br/>edge device"]
  end

  U --> VIP
  VIP --> LL
  VIP --> WEB
  LL --> ENG
  JET --> LL
  LL -. prompts · usage .-> STACK
  LAP -. builds .-> DOCS["docs.lab.example"]
```

## The lab at a glance

| | |
|---|---|
| Fleet | 2× DGX Spark (GB10 Grace Blackwell, 128 GB unified memory each), Jetson Orin, Raspberry Pi, x86 laptop |
| Cluster | k3s: 3 servers (both Sparks + Jetson) and an agent node; Argo CD app-of-apps, Kyverno admission, kube-vip front door |
| Models | [DGXMM](https://github.com/nikghodki/dgxmodelmanager) (its own public repo) serves vLLM / llama.cpp / Basalt on demand; LiteLLM fronts everything with per-key budgets and a DefenseClaw guardrail |
| Agents | Hermes on the Jetson, an ops agent on Temporal; each agent keeps a card, scopes, budget and DefenseClaw route in `agents/` |
| Observability | VictoriaMetrics, Loki, Tempo, Grafana; vmalert rules, Gatus and ntfy for uptime |
| Security | SOPS + age secrets (CI fails on plaintext), digest-pinned cosign-signed images, nightly full-history secret and dependency scans, a Cisco AIBOM of the AI components |
| Docs | 80 pages of operator documentation, built strict on every PR |
| Backups | restic on a timer, with restore runbooks |

## Quickstart

[QUICKSTART.md](QUICKSTART.md) takes you from an empty cluster to a synced
GitOps home with a model gateway, in about eight steps:

1. Push this repo to your GitHub.
2. Replace the identity placeholders (table in the Quickstart).
3. Generate your own age key and wire up SOPS (`examples/sops.yaml`).
4. Describe your machines (`examples/inventory.yml`, `examples/host_vars/`).
5. Install k3s on the first node.
6. Bootstrap Argo CD: `REPO_URL=... ./tools/bootstrap-argocd.sh`.
7. Bring up models: [DGXMM](https://github.com/nikghodki/dgxmodelmanager) on a
   GPU node, or point LiteLLM at any OpenAI-compatible endpoint.
8. Verify: `kubectl get applications -n argocd`, then `curl .../v1/models`.

## How a change gets in

```mermaid
flowchart LR
  PR["pull request"] --> CI["CI: lint · secret and dependency scans<br/>manifest checks · unit suites · strict docs build"]
  CI -->|green| MERGE["squash merge"]
  MERGE --> SYNC["Argo CD syncs the cluster<br/>typically under three minutes"]
  SYNC --> RUN["Kyverno admits only signed, digest-pinned images<br/>Ansible converges the hosts"]
```

CI also runs the DefenseClaw and Cisco AI scanners over the MCP tools and
skills in `tools/`. Rollback is a revert, never a hand fix: selfHeal puts
Git's version back within seconds.

## What's here

| Path | Holds |
|---|---|
| `hosts/` | Ansible inventory and roles: OS hardening, Tailscale, DefenseClaw, collectors, backups |
| `cluster/` | k3s applications, applied by Argo CD (app-of-apps in `cluster/bootstrap/`) |
| `agents/` | One folder per agent: card, scopes, budget, DefenseClaw route |
| `tools/` | Approved MCP servers with tool definitions and scan results; the Argo bootstrap script |
| `policies/` | DefenseClaw policies, Kyverno rules, Tailscale ACL example, NATS accounts |
| `models/` | The model catalog (alias and mode per model) |
| `secrets/` | SOPS-encrypted with age; the repo is safe to make public, the age key never is |
| `runbooks/` | What to do when something breaks |
| `decisions/` | Decision records: what was chosen, and what the alternatives were |
| `docs/`, `docs-site/` | Design story (D1–D27), architecture, and the full operator docs site |
| `examples/` | Template inventory, host vars, SOPS config and secrets workflow for a fresh fleet |

## Model hosting

The gateway is LiteLLM (`cluster/apps/litellm`): OpenAI-compatible, with a
DefenseClaw guardrail plugin, per-key budgets and usage traces. Two ways to
put models behind it:

- **[DGXMM](https://github.com/nikghodki/dgxmodelmanager)** — a model manager
  for DGX Spark-class nodes: it plans placement against the memory budget,
  serves vLLM/llama.cpp containers on demand, and registers models into
  LiteLLM automatically. One-command install; it is a separate repo by design.
- **Anything OpenAI-compatible** — point LiteLLM at vLLM, Ollama, or a hosted
  endpoint (`runbooks/litellm.md` covers keys, routes and rotation).

## Placeholders

The snapshot scrubbed the original fleet's identities. Replace these with
yours (the Quickstart has the full table and search commands):

| Placeholder | Means |
|---|---|
| `alex`, `alex@example.com` | the operator |
| `you@`, `family@`, `guest@example.com` | the tailnet ACL example's identities |
| `lab.example`, `*.lab.example` | the home domain and its services |
| `192.168.1.x` | the LAN (last octet keeps hosts distinct) |
| `100.64.0.x`, `tailnet-example` | Tailscale CGNAT addresses and tailnet name |
| `ghcr.io/alex`, `github.com/alex` | your container registry and repo |

## Docs

The operator docs — every host, service, network path, runbook and decision,
with status and known differences from the live state tracked honestly — live
in `docs-site/` (MkDocs Material, 80 pages). Build them:

```bash
pip install -r docs-site/requirements-docs.txt
mkdocs build --strict -f docs-site/mkdocs.yml -d /tmp/site
```

A broken link or a stale nav entry fails the build, so the docs stay honest.

## Security posture

- No plaintext secrets anywhere: `secrets/` and `cluster/**/*.enc.yaml` are
  SOPS-encrypted (KSOPS in-cluster); CI fails on anything else.
- Images run digest-pinned and cosign-signed; Kyverno rejects everything else.
- CI scans: gitleaks + TruffleHog (full history, nightly), Semgrep, OSV,
  Trivy, MCP/skill/A2A scanners, and a Cisco AIBOM inventory of AI components.
- Accepted scanner findings live in `.trivyignore.yaml` with a reason and an
  expiry date; nothing is ignored forever.

## Contributing

Changes land through pull requests; CI is the gate and GitOps is the deploy
path — nothing is applied to a cluster by hand. See
[CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md).

Licensed under Apache-2.0 (see [LICENSE](LICENSE)).