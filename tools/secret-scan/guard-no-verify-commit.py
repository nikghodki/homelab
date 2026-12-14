#!/usr/bin/env python3
"""Claude Code PreToolUse guard: block `git commit --no-verify`.

The system-wide secret scanner lives in ~/.githooks/pre-commit (via global
core.hooksPath). `--no-verify` (or a hooksPath override) bypasses it, so this
hook denies such Bash commands before they run. Humans can still use
--no-verify from a terminal; Claude must not silently skip the scan.

Exit 2 = block the tool call (message on stderr reaches Claude).
"""
import json
import re
import sys

GIT_FLAGS_SKIP_HOOKS = {"-n", "--no-verify", "--no-validate"}


def main() -> int:
    try:
        data = json.load(sys.stdin)
    except Exception:
        return 0  # malformed input: don't break the session
    cmd = (data.get("tool_input") or {}).get("command") or ""
    if not cmd:
        return 0

    # Quick check: does this command invoke git commit at all?
    if not re.search(r"(^|[;&|\s])git\s+(?:-\S+\s+)*commit\b", cmd):
        return 0

    # Walk tokens; find the `commit` keyword, then inspect flags after it,
    # ignoring anything that was quoted (shlex strips quotes, so we re-check
    # raw text for quote-wrapped regions to avoid flagging message content).
    # Simpler robust rule: only flag exact flag tokens (-n/--no-verify) that
    # appear OUTSIDE quotes, plus unambiguous env/config bypasses anywhere.
    quoted_spans = [(m.start(), m.end()) for m in re.finditer(r'"[^"]*"|\'[^\']*\'', cmd)]

    def in_quotes(pos: int) -> bool:
        return any(a <= pos < b for a, b in quoted_spans)

    for m in re.finditer(r"(?<!\S)(-n|--no-verify|--no-validate)(?!\S)", cmd):
        if not in_quotes(m.start()):
            return block("skips the secret-scanning pre-commit hook")

    if re.search(r"core\.hooksPath\s*=", cmd) and not in_quotes(0):
        return block("overriding core.hooksPath skips the secret-scanning pre-commit hook")
    if re.search(r"(^|[;&|\s])HUSKY\s*=\s*0\b", cmd):
        return block("HUSKY=0 skips git hooks")

    return 0


def block(why: str) -> int:
    sys.stderr.write(
        "BLOCKED: this git commit bypasses the system-wide secret scanner "
        f"({why}). Run the commit WITHOUT the bypass flag so gitleaks can "
        "scan the staged diff. If it is a genuine false positive, add "
        "'# gitleaks:allow' to the flagged line or a fingerprint to the repo's "
        ".gitleaksignore instead.\n"
    )
    return 2


if __name__ == "__main__":
    sys.exit(main())