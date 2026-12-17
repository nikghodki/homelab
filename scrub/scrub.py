#!/usr/bin/env python3
"""Build a sanitized public snapshot of the homelab repo.

The live repo is real infrastructure: real hosts, IPs, domains and
SOPS-encrypted secrets. This script copies the repo's *tracked* files into a
fresh output directory while applying the placeholder substitutions, deletions,
line strips, block strips and file-scoped rewrites defined in mapping.toml,
then copies the
public-only overlay (scrub/overlay/: QUICKSTART, examples/, the community
README - files that exist only in the public repo) on top, and verifies the
result:

  forbidden      - personal data that must not appear (fails the run, exit 1)
  forbidden_paths- files that must not exist in the output (fails the run)
  warn           - references left dangling by deletions (reported, not fatal)

Only tracked files are copied, so untracked local junk (.gstack/, caches,
backup files) can never leak. Binary files are copied verbatim. Substitution
rules apply in mapping order: write specific rules before general ones.
Overlay files are written as-is (already placeholder-clean) and win over
tracked-file copies; the verify pass scans them like everything else.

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


class ScrubError(RuntimeError):
    """A mapping rule could not be applied safely; the run aborts."""


# --------------------------------------------------------------------------
# scrubbing
# --------------------------------------------------------------------------

def scrub_tree(repo: Path, out: Path, mapping: dict, overlay: Path | None = None) -> dict:
    excludes = [glob_to_regex(e["glob"]) for e in mapping.get("exclude", [])]
    deletes = [(glob_to_regex(d["glob"]), d.get("reason", ""))
               for d in mapping.get("delete", [])]
    strips = [(glob_to_regex(s["file"]), re.compile(s["pattern"]), s.get("reason", ""))
              for s in mapping.get("strip", [])]
    block_strips = [(glob_to_regex(b["file"]), re.compile(b["start"]), re.compile(b["end"]),
                     b.get("reason", "")) for b in mapping.get("strip_block", [])]
    rewrites = [(glob_to_regex(r["file"]),
                 re.compile(r["find"], re.DOTALL if r.get("dotall") else 0),
                 r["replace"], r.get("reason", "")) for r in mapping.get("rewrite", [])]
    subs = []
    for r in mapping.get("substitute", []):
        if r.get("type") == "regex":
            subs.append((re.compile(r["find"]), r["replace"], r["find"]))
        else:
            subs.append((re.compile(re.escape(r["find"])), r["replace"], r["find"]))

    report = {"copied": 0, "changed": 0, "binary": 0, "missing": 0,
              "excluded": 0, "deleted": {}, "sub_counts": {}, "strip_counts": {},
              "rewrite_counts": {}, "overlay": 0}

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
        for file_pat, rw_pat, rw_repl, rw_reason in rewrites:
            if file_pat.match(rel):
                text, n = rw_pat.subn(rw_repl, text)
                if n == 0:
                    raise ScrubError(f"rewrite {rw_reason!r} did not match in {rel} - the "
                                     "upstream text changed; update mapping.toml")
                report["rewrite_counts"][rw_reason] = report["rewrite_counts"].get(rw_reason, 0) + n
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
        for file_pat, start_pat, end_pat, block_reason in block_strips:
            if not file_pat.match(rel):
                continue
            kept, in_block, n = [], False, 0
            for ln in text.splitlines(keepends=True):
                if in_block:
                    if end_pat.search(ln):
                        in_block = False  # the end line is kept and re-processed below
                    else:
                        n += 1
                        continue
                if start_pat.search(ln):
                    in_block = True
                    n += 1
                    continue
                kept.append(ln)
            if in_block:
                raise ScrubError(f"strip_block {block_reason!r} in {rel}: the end pattern never "
                                 "matched before EOF - refusing to truncate the file")
            if n:
                report["strip_counts"][block_reason] = report["strip_counts"].get(block_reason, 0) + n
                text = "".join(kept)
                changed = True
        dst.write_text(text, encoding="utf-8")
        report["copied"] += 1
        if changed:
            report["changed"] += 1

    if overlay is not None and overlay.is_dir():
        for src in sorted(overlay.rglob("*")):
            if not src.is_file():
                continue
            rel = src.relative_to(overlay).as_posix()
            dst = out / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(src.read_bytes())
            if src.stat().st_mode & 0o111:  # keep scripts executable in the snapshot
                dst.chmod(0o755)
            report["overlay"] += 1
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
    try:
        report = scrub_tree(repo, out, mapping, overlay=here / "overlay")
    except ScrubError as e:
        print(f"scrub: {e}", file=sys.stderr)
        return 2
    fails, warns = verify_tree(out, mapping)

    def log(*a) -> None:
        if not args.quiet:
            print(*a)

    log(f"scrub: {report['copied']} files copied ({report['changed']} changed, "
        f"{report['binary']} binary verbatim), {report['overlay']} overlay, "
        f"{sum(report['deleted'].values())} deleted, "
        f"{report['excluded']} excluded, {report['missing']} missing")
    for reason, n in sorted(report["deleted"].items(), key=lambda kv: -kv[1]):
        log(f"  deleted {n:4d}  {reason}")
    if report["sub_counts"]:
        log("  substitutions:")
        for label, n in sorted(report["sub_counts"].items(), key=lambda kv: -kv[1]):
            log(f"    {n:5d}  {label}")
    for reason, n in sorted(report["strip_counts"].items()):
        log(f"  stripped {n:3d} line(s): {reason}")
    for reason, n in sorted(report["rewrite_counts"].items()):
        log(f"  rewrote {n:3d} match(es): {reason}")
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