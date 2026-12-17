# Contributing

Everything in this repo is applied to a cluster or a fleet by machines, not by
hand: pull requests are the only way in, CI is the gate, and Argo CD / Ansible
are the deploy path. That makes the contribution flow simple — and it means
changes here are changes to real infrastructure somewhere.

## The flow

1. Branch from `main`, commit, push, open a PR.
2. CI runs (see `.github/workflows/pr-checks.yml`): linting (yamllint,
   shellcheck, ansible-lint, actionlint), secret scanning, dependency and
   config scanning (Semgrep, OSV, Trivy), Kubernetes manifest checks
   (kubeconform, Kyverno CLI), the docs site build (`mkdocs --strict`), and
   the unit-test suites.
3. Merge when green. Argo CD picks up `cluster/` changes within about three
   minutes; Ansible roles are run from the control node (`hosts/playbooks/`).

## Rules CI enforces (please pre-check these)

- No plaintext secrets: anything under `secrets/` or `cluster/**/*.enc.yaml`
  must be SOPS-encrypted (`.github/scripts/check-sops.sh`).
- Container images pinned by digest; GitHub actions pinned to commit SHAs.
- The docs site builds with `--strict`; dead links and broken anchors fail.
- Accepted scanner findings go in `.trivyignore.yaml` with a reason AND an
  `expired_at` date — nothing is ignored forever.

## Local checks

The workflows are the source of truth; the useful local commands:

```bash
yamllint .
.github/scripts/shellcheck.sh          # needs docker; or: shellcheck on *.sh
ansible-lint hosts/
python3 -m pytest -q .github/scripts/tests
pip install -r docs-site/requirements-docs.txt
mkdocs build --strict -f docs-site/mkdocs.yml -d /tmp/site
```

## Style

- Follow the file you're editing. Comments explain *why*, never *what*.
- New platform components go in `cluster/platform/<name>/` (project
  `platform`); new applications in `cluster/apps/<name>/` with an Application
  in `cluster/bootstrap/apps/` (see `cluster/README.md`).
- Significant choices get a decision record in `decisions/` (template:
  `decisions/0000-template.md`) — what was chosen, the alternatives, and why.
- Operational knowledge goes in `runbooks/`; the operator docs in
  `docs-site/content/docs/`.

## Reporting security issues

See [SECURITY.md](SECURITY.md). Please don't open public issues for them.