#!/usr/bin/env python3
"""Build a sanitized public snapshot of the homelab repo.

The live repo is real infrastructure: real hosts, IPs, domains and
SOPS-encrypted secrets. This script copies the repo's *tracked* files into a
fresh output directory while applying the placeholder substitutions, deletions
and line strips defined in mapping.toml, then verifies the result:

  forbidden      - personal data that must not appear (fails the run, exit 1)
  forbidden_paths- files that must not exist in the output (fails the run)
  warn           - references left dangling by deletions (reported, not fatal)

Only tracked files are copied, so untracked local junk (.gstack/, caches,
backup files) can never leak. Binary files are copied verbatim. Substitution
rules apply in mapping order: write specific rules before general ones.

Usage:
  scrub.py --out DIR [--repo PATH] [--mapping PATH] [--force] [--quiet]

Exit codes: 0 clean, 1 forbidden data found in the output, 2 usage/error.
Stdlib only, Python 3.11+ (tomllib).
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path


# --------------------------------------------------------------------------
# globbing: '**/' and '**' cross directory boundaries, '*' and '?' do not
# --------------------------------------------------------------------------

def glob_to_regex(glob: str) -> re.Pattern[str]:
    out, i, n = [], 0, len(glob)
    while i < n:
        if glob.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif glob.startswith("**", i):
            out.append(".*")
            i += 2
        else:
            c = glob[i]
            out.append("[^/]*" if c == "*" else "[^/]" if c == "?" else re.escape(c))
            i += 1
    return re.compile("^" + "".join(out) + "$")


def matches_any(rel: str, patterns: list[re.Pattern[str]]) -> bool:
    return any(p.match(rel) for p in patterns)


# --------------------------------------------------------------------------
# loading
# --------------------------------------------------------------------------

def load_mapping(path: Path) -> dict:
    with path.open("rb") as f:
        return tomllib.load(f)


def tracked_files(repo: Path) -> list[str]:
    proc = subprocess.run(["git", "-C", str(repo), "ls-files", "-z"],
                          check=True, capture_output=True)
    return sorted(p.decode() for p in proc.stdout.split(b"\0") if p)


# --------------------------------------------------------------------------
# scrubbing
# --------------------------------------------------------------------------

def scrub_tree(repo: Path, out: Path, mapping: dict) -> dict:
    excludes = [glob_to_regex(e["glob"]) for e in mapping.get("exclude", [])]
    deletes = [(glob_to_regex(d["glob"]), d.get("reason", ""))
               for d in mapping.get("delete", [])]
    strips = [(glob_to_regex(s["file"]), re.compile(s["pattern"]), s.get("reason", ""))
              for s in mapping.get("strip", [])]
    subs = []
    for r in mapping.get("substitute", []):
        if r.get("type") == "regex":
            subs.append((re.compile(r["find"]), r["replace"], r["find"]))
        else:
            subs.append((re.compile(re.escape(r["find"])), r["replace"], r["find"]))

    report = {"copied": 0, "changed": 0, "binary": 0, "missing": 0,
              "excluded": 0, "deleted": {}, "sub_counts": {}, "strip_counts": {}}

    for rel in tracked_files(repo):
        src = repo / rel
        if matches_any(rel, excludes):
            report["excluded"] += 1
            continue
        reason = next((r for pat, r in deletes if pat.match(rel)), None)
        if reason is not None:
            report["deleted"][reason] = report["deleted"].get(reason, 0) + 1
            continue
        if not src.exists():  # tracked but deleted in the worktree
            report["missing"] += 1
            continue
        dst = out / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.is_symlink():
            dst.symlink_to(src.readlink())
            report["copied"] += 1
            continue
        data = src.read_bytes()
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            dst.write_bytes(data)
            report["binary"] += 1
            report["copied"] += 1
            continue
        changed = False
        for pat, repl, label in subs:
            text, n = pat.subn(repl, text)
            if n:
                report["sub_counts"][label] = report["sub_counts"].get(label, 0) + n
                changed = True
        for file_pat, line_pat, strip_reason in strips:
            if file_pat.match(rel):
                lines = text.splitlines(keepends=True)
                kept = [ln for ln in lines if not line_pat.search(ln)]
                n = len(lines) - len(kept)
                if n:
                    report["strip_counts"][strip_reason] = report["strip_counts"].get(strip_reason, 0) + n
                    text = "".join(kept)
                    changed = True
        dst.write_text(text, encoding="utf-8")
        report["copied"] += 1
        if changed:
            report["changed"] += 1
    return report


# --------------------------------------------------------------------------
# verification
# --------------------------------------------------------------------------

def _scan(texts: dict[str, list[str]], pattern: re.Pattern[str]) -> list[str]:
    return [f"{rel}:{i + 1}" for rel, lines in texts.items()
            for i, ln in enumerate(lines) if pattern.search(ln)]


def verify_tree(out: Path, mapping: dict) -> tuple[list[str], list[str]]:
    verify = mapping.get("verify", {})
    fails: list[str] = []
    warns: list[str] = []

    texts: dict[str, list[str]] = {}
    for p in sorted(out.rglob("*")):
        if not p.is_file() or p.is_symlink():
            continue
        try:
            texts[str(p.relative_to(out))] = p.read_text(encoding="utf-8").splitlines()
        except (UnicodeDecodeError, OSError):
            pass  # binary: content scan does not apply

    for rule in verify.get("forbidden", []):
        hits = _scan(texts, re.compile(rule["pattern"]))
        if hits:
            fails.append(f"forbidden {rule['pattern']!r} ({rule.get('reason', '')}): "
                         f"{len(hits)} hit(s), e.g. " + ", ".join(hits[:5]))
    for rule in verify.get("forbidden_paths", []):
        pat = glob_to_regex(rule["glob"])
        hits = [rel for rel in texts if pat.match(rel)]
        if hits:
            fails.append(f"forbidden path {rule['glob']!r} ({rule.get('reason', '')}): "
                         f"{len(hits)} file(s), e.g. " + ", ".join(hits[:5]))
    for rule in verify.get("warn", []):
        hits = _scan(texts, re.compile(rule["pattern"]))
        if hits:
            warns.append(f"{rule['pattern']!r} ({rule.get('reason', 'dangling reference')}): "
                         f"{len(hits)} hit(s), e.g. " + ", ".join(hits[:5]))
    return fails, warns


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    here = Path(__file__).resolve().parent
    ap = argparse.ArgumentParser(description="Build a sanitized public snapshot of the homelab repo.")
    ap.add_argument("--out", required=True, type=Path, help="output directory (outside the repo)")
    ap.add_argument("--repo", type=Path, default=here.parent, help="repo to scrub (default: this repo)")
    ap.add_argument("--mapping", type=Path, default=here / "mapping.toml")
    ap.add_argument("--force", action="store_true", help="replace a non-empty --out")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)

    repo, out = args.repo.resolve(), args.out.resolve()
    if not (repo / ".git").exists():
        print(f"scrub: {repo} is not a git repo", file=sys.stderr)
        return 2
    if out.exists() and any(out.iterdir()):
        if not args.force:
            print(f"scrub: {out} exists and is not empty (use --force to replace it)", file=sys.stderr)
            return 2
        shutil.rmtree(out)
    out.mkdir(parents=True, exist_ok=True)

    mapping = load_mapping(args.mapping)
    report = scrub_tree(repo, out, mapping)
    fails, warns = verify_tree(out, mapping)

    def log(*a) -> None:
        if not args.quiet:
            print(*a)

    log(f"scrub: {report['copied']} files copied ({report['changed']} changed, "
        f"{report['binary']} binary verbatim), {sum(report['deleted'].values())} deleted, "
        f"{report['excluded']} excluded, {report['missing']} missing")
    for reason, n in sorted(report["deleted"].items(), key=lambda kv: -kv[1]):
        log(f"  deleted {n:4d}  {reason}")
    if report["sub_counts"]:
        log("  substitutions:")
        for label, n in sorted(report["sub_counts"].items(), key=lambda kv: -kv[1]):
            log(f"    {n:5d}  {label}")
    for reason, n in sorted(report["strip_counts"].items()):
        log(f"  stripped {n:3d} line(s): {reason}")
    if warns:
        log("warnings (dangling references, not fatal):")
        for w in warns:
            log(f"  ! {w}")
    if fails:
        log("FAILED - forbidden data in the output:")
        for f in fails:
            log(f"  X {f}")
        return 1
    log("verify: clean (no forbidden data)")
    return 0


if __name__ == "__main__":
    sys.exit(main())