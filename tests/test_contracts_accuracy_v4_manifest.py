"""Manifest integrity for contracts-accuracy-v4 (no browser)."""

import hashlib
import json
from pathlib import Path

EXP = Path(__file__).resolve().parent.parent / "experiments" \
    / "contracts-accuracy-v4"


def _manifest():
    with open(EXP / "manifest.json", encoding="utf-8") as fh:
        return json.load(fh)


def test_condition_labels_frozen():
    manifest = _manifest()
    assert [(c["id"], c["contract"], c["label"])
            for c in manifest["conditions"]] == [
        ("Q1", "gsearch", "no-flag"), ("Q2", "gsearch", "flag"),
        ("Q3", "gsearch", "flag"), ("Q4", "gsearch", "unavailable"),
        ("Q5", "gsearch", "no-flag"), ("O1", "so", "no-flag"),
        ("O2", "so", "flag"), ("O3", "so", "flag"),
        ("O4", "so", "unavailable")]


def test_run_files_bind_manifest():
    runs = sorted((EXP / "runs").glob("*/run.json"))
    assert runs, "no recorded run"
    manifest_sha = hashlib.sha256(
        (EXP / "manifest.json").read_bytes()).hexdigest()
    for path in runs:
        with open(path, encoding="utf-8") as fh:
            run = json.load(fh)
        assert run["manifest_sha256"] == manifest_sha, path
        assert len(run["conditions"]) == 9, path
        assert run["code_revision"] != "unknown", path
