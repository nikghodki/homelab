import importlib.util
import subprocess
import tomllib
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location("scrub", Path(__file__).parents[1] / "scrub.py")
scrub = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(scrub)

MAPPING = {
    "substitute": [
        {"find": "nghodki.ai", "replace": "lab.example"},
        {"find": r"192\.168\.86\.(\d+)", "replace": r"192.168.1.\1", "type": "regex"},
    ],
    "exclude": [{"glob": "draft/**", "reason": "test"}],
    "delete": [
        {"glob": "secrets/*.enc.yaml", "reason": "owner key"},
        {"glob": "robots/**", "reason": "out of scope"},
    ],
    "strip": [{"file": "docs/mkdocs.yml", "pattern": "kips", "reason": "kips nav"}],
    "verify": {
        "forbidden": [{"pattern": "nghodki", "reason": "owner domain"}],
        "forbidden_paths": [{"glob": "secrets/*.enc.yaml", "reason": "owner key"}],
        "warn": [{"pattern": "robots/", "reason": "dangling"}],
    },
}


@pytest.fixture()
def repo(tmp_path):
    r = tmp_path / "repo"
    (r / "secrets").mkdir(parents=True)
    (r / "robots").mkdir()
    (r / "draft").mkdir()
    (r / "docs").mkdir()
    (r / "README.md").write_text("front door at model.nghodki.ai, host 192.168.86.36\n")
    (r / "secrets" / "fleet.enc.yaml").write_text("api_key: ENC[AES256_GCM]")
    (r / "robots" / "governor.py").write_text("x = 1\n")
    (r / "draft" / "note.md").write_text("private draft\n")
    (r / "docs" / "mkdocs.yml").write_text("nav:\n  - services/kips.md\n  - services/other.md\n")
    (r / "img.png").write_bytes(bytes([0x89, 0x50, 0x4E, 0x47, 0x00, 0xFF]))
    subprocess.run(["git", "init", "-q", str(r)], check=True)
    subprocess.run(["git", "-C", str(r), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(r), "-c", "user.name=t", "-c", "user.email=t@t",
                    "commit", "-qm", "init"], check=True)
    return r


def run(repo, tmp_path, mapping=MAPPING, name="out", overlay=None):
    out = tmp_path / name
    report = scrub.scrub_tree(repo, out, mapping, overlay=overlay)
    return out, report


def mini_repo(tmp_path, files, name="repo2"):
    r = tmp_path / name
    for rel, content in files.items():
        p = r / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)
    subprocess.run(["git", "init", "-q", str(r)], check=True)
    subprocess.run(["git", "-C", str(r), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(r), "-c", "user.name=t", "-c", "user.email=t@t",
                    "commit", "-qm", "init"], check=True)
    return r


WORKFLOW = """\
jobs:
  checks:
    steps:
      - name: Pocket ID sync
        run: pytest
      - name: Robot safety governor
        working-directory: robots/x
        run: pytest
      - name: Sim job queue
        run: |
          pip install x
          pytest
  scans:
    steps:
      - name: Semgrep
        run: semgrep
"""


def test_strip_block_removes_whole_steps(tmp_path):
    r = mini_repo(tmp_path, {".github/workflows/pr-checks.yml": WORKFLOW})
    mapping = {**MAPPING, "strip_block": [{
        "file": ".github/workflows/pr-checks.yml",
        "start": r"^\s*- name: (Robot|Sim job)",
        "end": r"^\s*- name: |^\s{0,4}\S",
        "reason": "robot steps"}]}
    out, report = run(r, tmp_path, mapping=mapping)
    text = (out / ".github" / "workflows" / "pr-checks.yml").read_text()
    assert "Robot" not in text and "robots/x" not in text and "Sim job" not in text
    assert "Pocket ID sync" in text and "Semgrep" in text and "  scans:" in text
    assert report["strip_counts"]["robot steps"] == 7


def test_strip_block_refuses_to_run_past_end(tmp_path):
    r = mini_repo(tmp_path, {".github/workflows/wf.yml":
                             "jobs:\n  a:\n    steps:\n      - name: Robot one\n        run: pytest\n"})
    mapping = {**MAPPING, "strip_block": [{
        "file": ".github/workflows/wf.yml",
        "start": r"^\s*- name: Robot",
        "end": r"^\s*- name: |^jobs:",
        "reason": "robot steps"}]}
    with pytest.raises(scrub.ScrubError):
        scrub.scrub_tree(r, tmp_path / "out2", mapping)


def test_overlay_is_copied_and_wins(repo, tmp_path):
    overlay = tmp_path / "ov"
    overlay.mkdir()
    (overlay / "README.md").write_text("public readme\n")
    (overlay / "QUICKSTART.md").write_text("quick start\n")
    out, report = run(repo, tmp_path, overlay=overlay)
    assert (out / "README.md").read_text() == "public readme\n"  # overwrites the tracked one
    assert (out / "QUICKSTART.md").read_text() == "quick start\n"
    assert report["overlay"] == 2


def test_verify_scans_overlay_too(repo, tmp_path):
    overlay = tmp_path / "ov"
    overlay.mkdir()
    (overlay / "README.md").write_text("front door at model.nghodki.ai\n")
    out, _ = run(repo, tmp_path, overlay=overlay)
    fails, _ = scrub.verify_tree(out, MAPPING)
    assert any("nghodki" in f for f in fails)


def test_rewrite_applies_after_substitutions(repo, tmp_path):
    mapping = {**MAPPING, "rewrite": [
        {"file": "README.md", "find": "front door", "replace": "entry", "reason": "wording"}]}
    out, report = run(repo, tmp_path, mapping=mapping)
    assert "entry at model.lab.example" in (out / "README.md").read_text()
    assert report["rewrite_counts"]["wording"] == 1


def test_rewrite_without_a_match_fails_the_run(repo, tmp_path):
    mapping = {**MAPPING, "rewrite": [
        {"file": "README.md", "find": "a phrase that is not there", "replace": "", "reason": "stale"}]}
    with pytest.raises(scrub.ScrubError):
        scrub.scrub_tree(repo, tmp_path / "out2", mapping)


def test_glob_matching():
    assert scrub.glob_to_regex("robots/**").match("robots/a/b.py")
    assert scrub.glob_to_regex("**/*.crt").match("a/b.crt")
    assert scrub.glob_to_regex("**/*.crt").match("x.crt")
    assert not scrub.glob_to_regex("secrets/*.enc.yaml").match("secrets/sub/x.enc.yaml")
    assert scrub.glob_to_regex("cluster/**/*.enc.yaml").match("cluster/a/b.enc.yaml")


def test_substitutions_apply(repo, tmp_path):
    out, report = run(repo, tmp_path)
    text = (out / "README.md").read_text()
    assert "model.lab.example" in text
    assert "192.168.1.36" in text
    assert report["sub_counts"]["nghodki.ai"] == 1


def test_deletes_and_excludes(repo, tmp_path):
    out, report = run(repo, tmp_path)
    assert not (out / "secrets" / "fleet.enc.yaml").exists()
    assert not (out / "robots").exists()
    assert not (out / "draft").exists()
    assert report["deleted"]["owner key"] == 1
    assert report["excluded"] == 1


def test_strips_remove_matching_lines(repo, tmp_path):
    out, _ = run(repo, tmp_path)
    text = (out / "docs" / "mkdocs.yml").read_text()
    assert "kips" not in text
    assert "other.md" in text


def test_binary_copied_verbatim(repo, tmp_path):
    out, report = run(repo, tmp_path)
    assert (out / "img.png").read_bytes() == bytes([0x89, 0x50, 0x4E, 0x47, 0x00, 0xFF])
    assert report["binary"] == 1


def test_verify_fails_on_forbidden_data(repo, tmp_path):
    no_subs = {**MAPPING, "substitute": []}
    out, _ = run(repo, tmp_path, mapping=no_subs)
    fails, _ = scrub.verify_tree(out, MAPPING)
    assert any("nghodki" in f for f in fails)
    assert any("secrets/*.enc.yaml" in f for f in fails) or not (out / "secrets").exists()


def test_verify_clean_on_scrubbed_tree(repo, tmp_path):
    out, _ = run(repo, tmp_path)
    fails, warns = scrub.verify_tree(out, MAPPING)
    assert fails == []
    assert warns == []  # nothing in the fixture references the deleted paths


def test_real_mapping_parses_and_orders_rules():
    mapping = scrub.load_mapping(Path(__file__).parents[1] / "mapping.toml")
    finds = [r["find"] for r in mapping["substitute"]]
    # escaped domain forms must be substituted before the plain ones
    assert finds.index(r"\.nghodki\.ai") < finds.index(r"nghodki\.ai") < finds.index("nghodki.ai") < finds.index("nghodki")
    assert finds.index("nikghodki") < finds.index("nikhil")
    for section in ("exclude", "delete", "strip"):
        assert mapping[section], f"mapping.toml has no {section} rules"
    assert mapping["verify"]["forbidden"] and mapping["verify"]["warn"]