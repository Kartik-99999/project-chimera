"""Manifest integrity for contracts-accuracy-v5 (no browser)."""

import hashlib
import json
from pathlib import Path

EXP = Path(__file__).resolve().parent.parent / "experiments" \
    / "contracts-accuracy-v5"


def _manifest():
    with open(EXP / "manifest.json", encoding="utf-8") as fh:
        return json.load(fh)


def test_condition_labels_frozen():
    manifest = _manifest()
    assert [(c["id"], c["contract"], c["label"])
            for c in manifest["conditions"]] == [
        ("P1", "pypi", "no-flag"), ("P2", "pypi", "flag"),
        ("P3", "pypi", "unavailable"),
        ("W1", "wiki", "no-flag"), ("W2", "wiki", "flag"),
        ("S1", "sauce", "no-flag"), ("S2", "sauce", "flag"),
        ("G1", "gsearch", "no-flag"), ("G2", "gsearch", "flag"),
        ("X1", "pypi", "no-flag"),
        ("T1", "studio", "no-flag"), ("T2", "studio", "flag"),
        ("B1", "legacy-p1p3", "no-flag"),
        ("Z1", "pypi", "unavailable")]


def test_run_files_bind_manifest_and_agree():
    runs = sorted((EXP / "runs").glob("*/run.json"))
    assert runs, "no recorded run"
    manifest_sha = hashlib.sha256(
        (EXP / "manifest.json").read_bytes()).hexdigest()
    for path in runs:
        with open(path, encoding="utf-8") as fh:
            run = json.load(fh)
        assert run["manifest_sha256"] == manifest_sha, path
        assert len(run["conditions"]) == 14, path
        assert run["code_revision"] != "unknown", path
        for cond in run["conditions"]:
            assert cond["agree"] is True, (path, cond["id"])
