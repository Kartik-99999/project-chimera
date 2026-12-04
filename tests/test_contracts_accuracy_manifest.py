"""Manifest integrity for contracts-accuracy-v1 (no browser).

Guards the frozen experiment design: condition labels and the run
files' manifest binding. The experiment itself runs via
run_experiment.py; this test pins its inputs.
"""

import hashlib
import json
from pathlib import Path

EXP = Path(__file__).resolve().parent.parent / "experiments" \
    / "contracts-accuracy-v1"


def _manifest():
    with open(EXP / "manifest.json", encoding="utf-8") as fh:
        return json.load(fh)


def test_condition_labels_frozen():
    manifest = _manifest()
    assert [(c["id"], c["contract"], c["label"])
            for c in manifest["conditions"]] == [
        ("S1", "sauce", "no-flag"), ("S2", "sauce", "no-flag"),
        ("S3", "sauce", "flag"), ("S4", "sauce", "flag"),
        ("S5", "sauce", "flag"), ("S6", "sauce", "unavailable"),
        ("W1", "wiki", "no-flag"), ("W2", "wiki", "flag"),
        ("W3", "wiki", "flag"), ("W4", "wiki", "unavailable"),
        ("F1", "flipkart", "no-flag"), ("F2", "flipkart", "flag"),
        ("F3", "flipkart", "flag"), ("F4", "flipkart", "unavailable")]


def test_run_files_bind_manifest():
    runs = sorted((EXP / "runs").glob("*/run.json"))
    assert runs, "no recorded run"
    manifest_sha = hashlib.sha256(
        (EXP / "manifest.json").read_bytes()).hexdigest()
    for path in runs:
        with open(path, encoding="utf-8") as fh:
            run = json.load(fh)
        if path.parent.name == "20261204T160118Z":
            # Superseded run (short-title construction flaw; see its
            # NOTE.md): predates the fixture fix, so its manifest
            # binding is stale by design. Still exactly 14 records.
            assert len(run["conditions"]) == 14, path
            continue
        assert run["manifest_sha256"] == manifest_sha, path
        assert len(run["conditions"]) == 14, path
        assert run["code_revision"] != "unknown", path
