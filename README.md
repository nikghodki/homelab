# homelab

I run an AI lab at home. Two DGX Sparks, a Jetson Orin, a Raspberry Pi and an x86 laptop run a k3s cluster under
GitOps: models get served on demand behind an OpenAI-compatible gateway, every agent prompt passes a security
guardrail, and the fleet is observed and backed up like production. Nothing is configured by hand. A merged pull
request is the only way anything changes, and Argo CD and Ansible apply this repo from inside the home network;
GitHub never gets access into it.

```mermaid
flowchart TB
  U(["you · your phone · your coding agents"])

  subgraph FRONT["front door, k3s on both Sparks"]
    VIP["kube-vip · CoreDNS · Caddy<br/>*.nghodki.ai behind edge-auth (Pocket ID)"]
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
  LAP -. builds .-> DOCS["docs.nghodki.ai"]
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
| Docs | 86 pages, built strict on every PR, served two ways (below) |
| Backups | restic to the Jetson on a timer, with restore runbooks |

## How a change gets in

```mermaid
flowchart LR
  PR["pull request"] --> CI["CI: lint · secret and dependency scans<br/>manifest checks · unit suites · strict docs build"]
  CI -->|green| MERGE["squash merge"]
  MERGE --> SYNC["Argo CD syncs the cluster<br/>typically under three minutes"]
  SYNC --> RUN["Kyverno admits only signed, digest-pinned images<br/>Ansible converges the hosts"]
```

1. Open a pull request.
2. CI runs: lint, secret scanning, code / dependency / configuration scanning, Kubernetes manifest checks,
   DefenseClaw and Cisco AI scanners for MCP tools and skills, the unit-test suites, and the docs site built
   `--strict` (a broken link fails the PR).
3. Merge when everything is green. Argo CD has the cluster running it within about three minutes; Ansible
   covers the hosts. Rollback is a revert, never a hand fix: selfHeal puts Git's version back within seconds.

## Layout

| Folder | Holds | Applied by |
|---|---|---|
| `hosts/` | Ansible inventory and roles for every device (OS hardening, Tailscale, DefenseClaw, collectors) | Ansible, from home |
| `cluster/` | k3s applications | Argo CD |
| `models/` | DGXMM catalog: model, alias, mode | DGXMM |
| `agents/` | One folder per agent: card, scopes, budget, DefenseClaw route | CI generates keys and permissions |
| `tools/` | Approved MCP servers, with their tool definitions and scan results | LiteLLM MCP gateway |
| `policies/` | DefenseClaw policies, Kyverno rules, Tailscale ACL, NATS accounts | Each system |
| `robots/` | Robot descriptions, tasks, policies, safety limits, Zenoh config | Ansible / training jobs |
| `secrets/` | Secrets encrypted with SOPS + age (never plaintext) | Decrypted only inside the home network |
| `runbooks/` | What to do when something breaks | People and the ops agent |
| `decisions/` | Decisions made after the design doc | — |

## Docs

| Where | What |
|---|---|
| [nikghodki.github.io/homelab](https://nikghodki.github.io/homelab/) | The operator docs, public mirror, rebuilt from `main` on every docs change |
| [docs.nghodki.ai](https://docs.nghodki.ai) | The canonical site, behind the front door's sign-in (Pocket ID, `admins`) |
| [docs/design.md](docs/design.md) · [docs/architecture.md](docs/architecture.md) · [docs/project-plan.md](docs/project-plan.md) | The design story: requirements, decisions D1–D27, components, network, phases |

Every host, service, network path, runbook and decision has a page, with status and known differences from the
live state tracked honestly (`docs-site/content/docs/decisions/discrepancies.md`).

## Rules

- No plaintext secrets: anything under `secrets/` must be SOPS-encrypted (CI checks).
- Third-party tools run in CI as container images pinned by digest; GitHub actions are pinned to commit SHAs.
  Renovate proposes updates.
- Changes go through pull requests; the two required checks (lint, docs, secrets, Kubernetes, unit tests, and
  scans) gate every merge.

---

A sanitized, template-ready snapshot of this repo, with placeholders instead of my fleet's details and a
quickstart for standing up your own, is in the works. The model manager is public today:
[DGXMM](https://github.com/nikghodki/dgxmodelmanager).