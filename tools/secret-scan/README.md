# secret-scan — system-wide commit gate (gitleaks)

Blocks `git commit` when the staged diff contains what looks like a secret, on every
machine that clones repos. Installed 2026-12-10, the day the stray Bedrock tokens were
purged from the fleet (see `runbooks/secret-scan.md`).

Two layers:

| Layer | File | What it stops |
|---|---|---|
| git pre-commit hook | `pre-commit` | Any commit whose **staged diff** trips a gitleaks rule. Set as the global hook via `git config --global core.hooksPath ~/.githooks`, so it applies to every repo for that user. Chains to a repo-local `.git/hooks/pre-commit` if one exists (git stops running those on its own once `core.hooksPath` is set). |
| Claude Code guard | `guard-no-verify-commit.py` | Claude trying `git commit --no-verify` / `-n`, `core.hooksPath=` overrides, or `HUSKY=0` — the ways an agent would silently skip layer 1. Registered as a PreToolUse hook (matcher `Bash`) in `~/.claude/settings.json`. Humans keep `--no-verify` from a terminal. |

Supporting files:

- `gitleaks.toml` — gitleaks' default rules plus an allowlist of **known-fake** values
  (AWS docs example keys, defenseclaw/gstack test fixtures). Widening it means those
  patterns are never flagged anywhere again; treat edits as security review.
- `install.sh` — one machine, macOS or Linux. Installs gitleaks (brew on macOS, pinned
  release tarball into `~/.local/bin` on Linux), deploys the hook + config + guard,
  registers the guard in Claude settings (backs it up first), then proves the gate works
  with a throwaway repo. Idempotent — run it again to repair.
- `install-remote.sh` — same, over SSH: `./install-remote.sh <ssh-target>`.

## Install on a new machine

```bash
./install.sh                                  # locally
./install-remote.sh nikjetson@192.168.86.211  # remote Linux box
```

## Verify anywhere

```bash
git config --global core.hooksPath            # -> ~/.githooks
mkdir /tmp/hooktest && cd /tmp/hooktest && git init -q
echo 'AWS_KEY = "AKIA7Q2M9X4B6C8D3F5H"' > s.py && git add s.py  # gitleaks:allow (synthetic self-test key) # nosemgrep: generic.secrets.security.detected-aws-access-key-id-value.detected-aws-access-key-id-value
git commit -m test                            # must print COMMIT BLOCKED
```

## Escape hatches (deliberate use only, never for real secrets)

- `# gitleaks:allow` at the end of the flagged line
- a fingerprint in the repo's `.gitleaksignore`
- `git commit --no-verify` — humans only; the Claude guard blocks it for agents

The hook **fails open** with a warning if the gitleaks binary disappears, so a broken
install never locks everyone out of committing.

Fleet status and troubleshooting: `runbooks/secret-scan.md`.