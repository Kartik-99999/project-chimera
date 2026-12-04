"""Manifest integrity for verifier-accuracy-v1 (no browser).

Guards the frozen experiment design: fixture bytes, condition labels,
and the run file's manifest binding. The experiment itself runs via
run_experiment.py (needs Chromium); this test pins its inputs.
"""

import hashlib
import json
from pathlib import Path

EXP = Path(__file__).resolve().parent.parent / "experiments" \
    / "verifier-accuracy-v1"


def _manifest():
    with open(EXP / "manifest.json", encoding="utf-8") as fh:
        return json.load(fh)


def test_fixture_hashes_match_manifest():
    manifest = _manifest()
    assert set(manifest["fixtures_sha256"]) == {
        p.name for p in (EXP / "fixtures").glob("*.html")}
    for name, want in manifest["fixtures_sha256"].items():
        data = (EXP / "fixtures" / name).read_bytes()
        assert hashlib.sha256(data).hexdigest() == want, name


def test_condition_labels_frozen():
    manifest = _manifest()
    assert [(c["id"], c["label"]) for c in manifest["conditions"]] == [
        ("B1", "no-flag"), ("B2", "no-flag"), ("B3", "flag"),
        ("B4", "no-flag"), ("B5", "flag"), ("B6", "flag"),
        ("B7", "flag"), ("B8", "no-flag"), ("B9", "flag"),
        ("B10", "flag"), ("E1", "unavailable"), ("E2", "unavailable"),
        ("E3", "unavailable")]


def test_run_file_binds_manifest():
    runs = sorted((EXP / "runs").glob("*/run.json"))
    assert runs, "no recorded run"
    manifest_sha = hashlib.sha256(
        (EXP / "manifest.json").read_bytes()).hexdigest()
    for path in runs:
        with open(path, encoding="utf-8") as fh:
            run = json.load(fh)
        assert run["manifest_sha256"] == manifest_sha, path
        assert len(run["conditions"]) == 13, path
        assert run["environment"]["chromium"], path
        assert run["code_revision"] != "unknown", path
