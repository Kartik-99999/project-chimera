"""Manifest integrity for contracts-accuracy-v2 (no browser)."""

import hashlib
import json
from pathlib import Path

EXP = Path(__file__).resolve().parent.parent / "experiments" \
    / "contracts-accuracy-v2"


def _manifest():
    with open(EXP / "manifest.json", encoding="utf-8") as fh:
        return json.load(fh)


def test_condition_labels_frozen():
    manifest = _manifest()
    assert [(c["id"], c["contract"], c["label"])
            for c in manifest["conditions"]] == [
        ("C1", "crates", "no-flag"), ("C2", "crates", "flag"),
        ("C3", "crates", "flag"), ("C4", "crates", "flag"),
        ("C5", "crates", "no-flag"), ("T1", "steam", "no-flag"),
        ("T2", "steam", "flag"), ("T3", "steam", "flag"),
        ("T4", "steam", "unavailable")]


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
