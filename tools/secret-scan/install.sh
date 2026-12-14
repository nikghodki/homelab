#!/usr/bin/env bash
# Install the system-wide secret-scanning commit gate on this machine.
#
#   tools/secret-scan/install.sh          # run from a clone of this repo, any box
#
# Works on macOS (gitleaks via Homebrew) and Linux (gitleaks from the pinned
# GitHub release tarball into ~/.local/bin). Idempotent: run it again to
# repair. What it does:
#
#   1. installs gitleaks if missing
#   2. deploys pre-commit + gitleaks.toml to ~/.githooks/
#   3. sets git config --global core.hooksPath ~/.githooks
#   4. deploys the Claude Code guard (~/.claude/hooks/guard-no-verify-commit.py)
#      and registers it as a PreToolUse hook (backs settings.json up first)
#   5. self-verifies with a throwaway repo: a secret commit MUST be blocked
#
# Runbook: runbooks/secret-scan.md. Do not run this from inside the folder it
# copies if that folder is on a path it deletes; it uses mktemp and cleans up.
set -u -o pipefail

GL_VERSION=8.30.1
HOOKS_DIR="$HOME/.githooks"
CLAUDE_HOOKS_DIR="$HOME/.claude/hooks"
CLAUDE_SETTINGS="$HOME/.claude/settings.json"
SRC_DIR="$(cd "$(dirname "$0")" && pwd)"

say() { printf '%s\n' "$*"; }
ok()  { printf '  ok    %s\n' "$*"; }
warn(){ printf '  WARN  %s\n' "$*"; }
fail(){ printf '  FAIL  %s\n' "$*"; exit 1; }

# ---------------------------------------------------------------------------------------------------------------------
# 1. gitleaks binary
# ---------------------------------------------------------------------------------------------------------------------
install_gitleaks() {
  if command -v gitleaks >/dev/null 2>&1; then
    ok "gitleaks already installed: $(command -v gitleaks) ($(gitleaks version 2>/dev/null | head -1))"
    return 0
  fi
  for cand in "$HOME/.local/bin/gitleaks" /opt/homebrew/bin/gitleaks /usr/local/bin/gitleaks; do
    if [[ -x "$cand" ]]; then
      ok "gitleaks already installed: $cand"
      return 0
    fi
  done

  case "$(uname -s)" in
    Darwin)
      command -v brew >/dev/null 2>&1 || fail "gitleaks missing and no Homebrew; install brew or gitleaks manually"
      say "==> installing gitleaks via brew"
      brew install gitleaks >/dev/null && ok "brew install gitleaks" || fail "brew install gitleaks failed"
      ;;
    Linux)
      case "$(uname -m)" in
        aarch64|arm64) arch=arm64 ;;
        x86_64)        arch=x64   ;;
        *) fail "unsupported architecture: $(uname -m)" ;;
      esac
      tmp="$(mktemp -d)"
      say "==> downloading gitleaks $GL_VERSION linux_$arch"
      curl -fsSL -o "$tmp/gitleaks.tar.gz" \
        "https://github.com/gitleaks/gitleaks/releases/download/v${GL_VERSION}/gitleaks_${GL_VERSION}_linux_${arch}.tar.gz" \
        || fail "download failed"
      tar xzf "$tmp/gitleaks.tar.gz" -C "$tmp" gitleaks || fail "extract failed"
      mkdir -p "$HOME/.local/bin"
      install -m 0755 "$tmp/gitleaks" "$HOME/.local/bin/gitleaks"
      rm -rf "$tmp"
      ok "installed to $HOME/.local/bin/gitleaks"
      ;;
    *) fail "unsupported OS: $(uname -s)" ;;
  esac
}

# ---------------------------------------------------------------------------------------------------------------------
# 2. hooks dir: pre-commit + config
# ---------------------------------------------------------------------------------------------------------------------
deploy_hooks() {
  mkdir -p "$HOOKS_DIR"
  install -m 0755 "$SRC_DIR/pre-commit" "$HOOKS_DIR/pre-commit"
  install -m 0644 "$SRC_DIR/gitleaks.toml" "$HOOKS_DIR/gitleaks.toml"
  ok "deployed $HOOKS_DIR/{pre-commit,gitleaks.toml}"

  current="$(git config --global core.hooksPath 2>/dev/null || true)"
  # shellcheck disable=SC2088  # '~/.githooks' matched literally on purpose: git stores whatever was set and expands ~ at runtime
  if [[ "$current" == "$HOOKS_DIR" || "$current" == '~/.githooks' ]]; then
    ok "core.hooksPath already set"
  elif [[ -n "$current" ]]; then
    warn "core.hooksPath is set to '$current' — leaving it alone; point it at $HOOKS_DIR yourself if that was not deliberate"
  else
    git config --global core.hooksPath "$HOOKS_DIR"
    ok "set core.hooksPath -> $HOOKS_DIR"
  fi
}

# ---------------------------------------------------------------------------------------------------------------------
# 3. Claude Code guard (only where Claude Code lives)
# ---------------------------------------------------------------------------------------------------------------------
deploy_guard() {
  if [[ ! -d "$HOME/.claude" ]]; then
    warn "no ~/.claude — skipping the Claude Code guard"
    return 0
  fi
  command -v python3 >/dev/null 2>&1 || { warn "no python3 — skipping the Claude Code guard"; return 0; }

  mkdir -p "$CLAUDE_HOOKS_DIR"
  install -m 0755 "$SRC_DIR/guard-no-verify-commit.py" "$CLAUDE_HOOKS_DIR/guard-no-verify-commit.py"
  ok "deployed $CLAUDE_HOOKS_DIR/guard-no-verify-commit.py"

  if [[ -f "$CLAUDE_SETTINGS" ]]; then
    cp "$CLAUDE_SETTINGS" "$CLAUDE_SETTINGS.pre-secret-scan.bak"
  fi
  python3 - "$CLAUDE_SETTINGS" <<'PY' || fail "registering the guard in settings.json failed"
import json, os, sys
path = sys.argv[1]
settings = {}
if os.path.exists(path):
    try:
        with open(path) as f:
            settings = json.load(f)
    except Exception as e:
        sys.exit(f"cannot parse {path}: {e}")
entry = {
    "matcher": "Bash",
    "hooks": [{
        "type": "command",
        "command": f"python3 {os.path.expanduser('~')}/.claude/hooks/guard-no-verify-commit.py",
        "timeout": 5,
    }],
    "_source": "secret-scan-guard",
}
pre = settings.setdefault("hooks", {}).setdefault("PreToolUse", [])
already = any(h.get("_source") == "secret-scan-guard" for h in pre)
for h in pre:  # keep the command path current even if already registered
    if h.get("_source") == "secret-scan-guard":
        h.clear(); h.update(entry)
        already = "updated"
if already is False:
    pre.append(entry)
with open(path, "w") as f:
    json.dump(settings, f, indent=2)
    f.write("\n")
print(f"  ok    guard {'re-registered' if already == 'updated' else 'already registered' if already else 'registered'} in {path}")
PY
}

# ---------------------------------------------------------------------------------------------------------------------
# 4. self-verification: a staged secret MUST block the commit
# ---------------------------------------------------------------------------------------------------------------------
verify() {
  tmp="$(mktemp -d)"
  # Capture instead of piping into grep -q: with pipefail, grep exiting early on
  # the match SIGPIPEs the hook mid-write and the pipeline reports failure even
  # though the commit was correctly blocked.
  out="$(
    cd "$tmp" || exit 1
    git init -q -b main . || git init -q .
    git config user.email t@t.local
    git config user.name secret-scan-verify
    echo 'AWS_KEY = "AKIA7Q2M9X4B6C8D3F5H"' > secrets.py  # gitleaks:allow (synthetic self-test key — must stay OUT of the allowlist so the blocked-commit test still fails closed) # nosemgrep: generic.secrets.security.detected-aws-access-key-id-value.detected-aws-access-key-id-value
    git add secrets.py
    git commit -m blocked 2>&1
    true
  )"
  rm -rf "$tmp"
  if [[ "$out" == *"COMMIT BLOCKED"* ]]; then
    ok "verification: secret commit BLOCKED"
  else
    fail "verification: a commit containing an AWS key was NOT blocked — the gate is not working"
  fi
}

say "==> secret-scan install (gitleaks $GL_VERSION, macOS/Linux)"
install_gitleaks
deploy_hooks
deploy_guard
verify
say ""
say "Done. Every git repo for this user now scans its staged diff before committing."
say "Escape hatches: '# gitleaks:allow' on the line, the repo's .gitleaksignore, or (humans only) git commit --no-verify."