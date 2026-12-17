# Security policy

## Reporting a vulnerability

Please report security issues through GitHub's private vulnerability
reporting for this repo (the "Security" tab → "Report a vulnerability"),
rather than public issues. Best effort, no bounty — this is a homelab
reference implementation.

## Scope

The configurations, policies, scripts and documentation in this repo. Findings
in the upstream projects it deploys (k3s, Argo CD, LiteLLM, Kyverno,
DefenseClaw, ...) belong to those projects' own policies; this repo's job is
to pin, scan and gate them.

## What's already in place

Defense in depth, because a homelab repo becomes real infrastructure
somewhere:

- **Secrets**: SOPS + age encryption for everything sensitive; CI fails on
  plaintext; the age private key never touches GitHub.
- **Supply chain**: images digest-pinned and cosign-signed (keyless, OIDC);
  Kyverno rejects unsigned or latest-tagged images; actions pinned to SHAs;
  Renovate proposes updates.
- **Scanning (every PR, plus nightly full-history)**: gitleaks + TruffleHog,
  Semgrep, OSV-Scanner, Trivy (with expiring, reasoned ignores), MCP/skill/A2A
  scanners for the agent plane, and a Cisco AIBOM inventory of AI components.
- **Admission**: Kyverno policies (no privileged pods, resource limits,
  digest-pinned and signed images, restricted registries).
- **Agent safety**: DefenseClaw policies gate MCP tools and skills
  (quarantine/disable/block on critical findings), with an LLM-judged watcher.

## If you run this fleet

- Rotate the age key if the control node may be compromised
  (`runbooks/age-key.md`, "Rotation").
- The `argocd/sops-age` secret can decrypt every SOPS file in the repo; treat
  cluster-admin on the cluster as equivalent to holding the key.
- Review `.trivyignore.yaml` on the expiry dates — accepted findings expire
  for a reason.