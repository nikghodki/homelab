# Secret-scanning commit gate (gitleaks, system-wide)

Every machine that clones repos scans each commit's staged diff with gitleaks before
git writes it, and Claude Code is separately blocked from skipping that scan. The tool
lives in this repo (`tools/secret-scan/`) and is deployed from there; the installed
copies are `~/.githooks/` and `~/.claude/hooks/`. Installed 2026-12-10, after a real
Bedrock API token was found sitting in git-ignored `.env` files, config backups and
shell history across the fleet (see "Why" below).

| | |
|---|---|
| Tool | `tools/secret-scan/` — `install.sh` (macOS + Linux, idempotent), `install-remote.sh <ssh-target>`, the `pre-commit` hook, `gitleaks.toml`, `guard-no-verify-commit.py`, README |
| Scanner | gitleaks 8.30.1 (pinned). macOS: Homebrew. Linux: release tarball → `~/.local/bin` |
| Wiring | `git config --global core.hooksPath ~/.githooks` → every repo for that user. The hook chains to a repo-local `.git/hooks/pre-commit` if one exists (git stops running `.git/hooks/*` on its own once `core.hooksPath` is set) |
| Agent guard | PreToolUse hook (matcher `Bash`) in `~/.claude/settings.json`: exit-2 blocks `git commit --no-verify` / `-n`, `core.hooksPath=` overrides and `HUSKY=0` outside quoted strings. Humans keep `--no-verify` from a terminal |
| Config | `~/.githooks/gitleaks.toml`: gitleaks' default rules + an allowlist of **known-fake** values (AWS docs example keys, defenseclaw/gstack test fixtures). Editing the allowlist is a security review: an allowlisted pattern is never flagged again, anywhere |
| Fleet status | Complete: Mac ✓, dgx-1 ✓, dgx-2 ✓, Jetson ✓ (installed 2026-12-10; all verified — a secret commit prints COMMIT BLOCKED). Guard registered everywhere except dgx-2 (no `~/.claude`) |
| Relationship to SOPS | `secrets/` in *this repo* stays encrypted at rest (SOPS + age, `docs-site/.../security/secrets.md`); this gate stops plaintext secrets from ever entering *any* repo's history on any machine. They are different layers, not alternatives |

## Why

2026-12-10: an audit of every repo on the Mac found a real AWS Bedrock token in
`roboclaw/agents/research-companion/.env` plus ~80 copies in backups, session
transcripts and shell history (all redacted in place; the token itself was revoked in
the console). Nothing had reached a commit — but nothing would have stopped it either.
The gate now blocks that class of mistake at the only moment that matters: before the
object is written. The agent-side guard exists because the first bypass an AI coding
tool reaches for is `--no-verify`.

## Install on a new machine

```bash
# locally (any clone of this repo)
tools/secret-scan/install.sh

# remote Linux box over ssh
tools/secret-scan/install-remote.sh <user@host>
```

Both end with a self-verification: a throwaway repo whose staged diff contains an AWS
key-shaped string must be BLOCKED. If verification fails, the installer exits 1 —
assume the gate is not working and fix before trusting it.

`install.sh` is idempotent and backs up `~/.claude/settings.json`
(`.pre-secret-scan.bak`) before touching it. It does not touch per-repo files.

## Check an existing machine

```bash
git config --global core.hooksPath          # -> ~/.githooks
gitleaks version || ~/.local/bin/gitleaks version

# blocked-test (safe: throwaway repo in /tmp)
rm -rf /tmp/hooktest && mkdir /tmp/hooktest && cd /tmp/hooktest && git init -q
echo 'AWS_KEY = "AKIA7Q2M9X4B6C8D3F5H"' > s.py && git add s.py  # gitleaks:allow (synthetic self-test key) # nosemgrep: generic.secrets.security.detected-aws-access-key-id-value.detected-aws-access-key-id-value
git commit -m test        # must print the COMMIT BLOCKED banner; re-run clean commit after rm s.py
```

## When a commit is blocked

1. Read the redacted finding gitleaks prints (values are masked).
2. Real secret? Remove it from the staged change, rotate the credential, then commit.
   A secret that reached a commit needs rotation regardless of the gate.
3. False positive? Add `# gitleaks:allow` to the end of the flagged line, or a
   fingerprint to the repo's `.gitleaksignore`. Both are visible in the diff — that is
   the point. Do not widen `gitleaks.toml`'s allowlist for one repo's fixture; that
   file is fleet-wide.
4. Never `--no-verify` for a real secret. Humans may use it deliberately; Claude is
   blocked from it by the PreToolUse guard.

## Known sharp edges

- **Fails open.** If the gitleaks binary disappears, the hook prints a warning and
  allows the commit rather than locking everyone out. A machine that suddenly logs
  "gitleaks not found" should be repaired (`install.sh` again), not ignored.
- **Staged diff only.** The hook scans what would be committed, not the working tree.
  A secret sitting uncommitted in `.env` is invisible to it — that's what the
  comprehensive audits (and git-ignored `.env` hygiene) are for.
- **Husky / per-repo `core.hooksPath`.** A repo that sets its own local
  `core.hooksPath` (husky does) overrides the global one and silently bypasses the
  gate. None of the 37 audited repos did as of install day; if one starts, chain the
  global hook from its local hook.
- **The guard is heuristic.** It pattern-matches bypass flags in Bash commands; it is
  a seatbelt against a well-meaning agent, not a security boundary against a
  determined one.

## Updating

Edit `tools/secret-scan/` here, then re-run `install.sh` (or `install-remote.sh`) on
each machine. Bumping the gitleaks version means editing `GL_VERSION` in `install.sh`
and the release URL together.