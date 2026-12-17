# homelab

Everything needed to run an AI lab at home, as code. A k3s cluster applied by
GitOps (Argo CD), a LiteLLM gateway in front of local model serving, agent
hosting with scoped contracts, full observability (metrics, logs, traces,
alerting), and defense in depth: SOPS-encrypted secrets, Kyverno admission
policies, DefenseClaw scanning, and CI that polices digest pinning, signatures
and dependency vulnerabilities on every pull request.

This repo is a sanitized snapshot of a working two-DGX-Spark fleet. It doubles
as a reference implementation: every pattern in it runs somewhere real, and
the placeholders (see below) are what you replace to make it yours.

## Quickstart

[QUICKSTART.md](QUICKSTART.md) takes you from an empty cluster to a synced
GitOps home with a model gateway, in about eight steps. The short version:

1. Push this repo to your GitHub.
2. Replace the identity placeholders (table in the Quickstart).
3. Generate your own age key and wire up SOPS (`examples/sops.yaml`).
4. Describe your machines (`examples/inventory.yml`, `examples/host_vars/`).
5. Install k3s on the first node.
6. Bootstrap Argo CD: `REPO_URL=... ./tools/bootstrap-argocd.sh`.
7. Bring up models: [DGXMM](https://github.com/nikghodki/dgxmodelmanager) on a
   GPU node, or point LiteLLM at any OpenAI-compatible endpoint.
8. Verify: `kubectl get applications -n argocd`, then `curl .../v1/models`.

## What's here

| Path | Holds |
|---|---|
| `hosts/` | Ansible inventory and roles: OS hardening, Tailscale, DefenseClaw, collectors, backups |
| `cluster/` | k3s applications, applied by Argo CD (app-of-apps in `cluster/bootstrap/`) |
| `agents/` | One folder per agent: card, scopes, budget, DefenseClaw route |
| `tools/` | Approved MCP servers with tool definitions and scan results; the Argo bootstrap script |
| `policies/` | DefenseClaw policies, Kyverno rules, Tailscale ACL, NATS accounts |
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
| `family1`, `guest1` | tailnet ACL identities (example only) |
| `lab.example`, `*.lab.example` | the home domain and its services |
| `192.168.1.x` | the LAN (last octet keeps hosts distinct) |
| `100.64.0.x`, `tailnet-example` | Tailscale CGNAT addresses and tailnet name |
| `ghcr.io/alex`, `github.com/alex` | your container registry and repo |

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