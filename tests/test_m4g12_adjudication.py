"""M4-G12: disagreement-resolution tooling + packet integrity.

Resolution recording is exercised on small synthetic packets in
tmp dirs (clearly marked, never the real audit). The real
184-episode packet is only read: integrity pins assert it is
byte-stable, still 0/184, and that the answer key is preserved
(hash only — never parsed or unblinded). No test synthesizes,
completes, or scores human adjudications.
"""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

from tools.adjudication import (
    RESOLUTIONS_SCHEMA,
    audit_status,
    merge_resolutions,
    reviewer_consensus,
    validate_resolutions,
)
from tools.mini_review import AUDIT_DECISIONS_SCHEMA

ROOT = Path(__file__).resolve().parent.parent
PACKET_DIR = ROOT / "artifacts" / "audit-full-v1" / "review"

PACKET_SHA256 = (
    "fd846db60e83f40489fce8f05cadd05648f0393fe4eb23516fabb32188fa1ce7")
ANSWER_KEY_SHA256 = (
    "edfc55ea6465680b4454f4cae8d8bcf4b2ff34d9ad150a168da22c6b3a05aa9e")


def _synthetic_packet():
    return {"episodes": [
        {"key": f"syn-{i}", "run_id": "synthetic",
         "population": "synthetic-test-population"}
        for i in range(3)]}


def _synthetic_decisions(reviewer, votes):
    return {"schema": AUDIT_DECISIONS_SCHEMA, "reviewer": reviewer,
            "packet": "synthetic", "packet_sha256": None,
            "decisions": votes}


def _checks(t1, t2, t3):
    return {"checks": {"P1": t1, "P2": t2, "P3": t3}}


def _entry(**over):
    base = {"resolved_by": "syn-owner",
            "checks": {"P1": True, "P2": False, "P3": True},
            "rationale": "synthetic rationale for tooling test",
            "decided_at": "2026-12-12"}
    base.update(over)
    return base


def _doc(entries, **over):
    base = {"schema": RESOLUTIONS_SCHEMA, "packet": "synthetic",
            "packet_sha256": None, "resolutions": entries}
    base.update(over)
    return base


def _disagreements():
    packet = _synthetic_packet()
    alice = _synthetic_decisions("syn-alice", {
        "syn-0": _checks(True, True, True),
        "syn-1": _checks(True, True, True)})
    bob = _synthetic_decisions("syn-bob", {
        "syn-0": _checks(True, False, True)})
    out = reviewer_consensus(packet, [alice, bob])
    return [r["key"] for r in out["consensus"]["disagreements"]]


# -- validation ------------------------------------------------------


def test_validate_resolutions_accepts_good_doc():
    assert _disagreements() == ["syn-0"]
    errors = validate_resolutions(
        "sha", ["syn-0"], _doc({"syn-0": _entry()}))
    assert errors == []


def test_validate_resolutions_rejects_bad_docs():
    keys = ["syn-0"]
    bad_schema = _doc({"syn-0": _entry()},
                      schema="other/1")
    assert any("schema" in e for e in validate_resolutions(
        "sha", keys, bad_schema))
    assert validate_resolutions("sha", keys, []) != []
    assert any("packet_sha256" in e for e in validate_resolutions(
        "sha", keys, _doc({"syn-0": _entry()},
                          packet_sha256="other")))
    assert any("never disputed" in e for e in validate_resolutions(
        "sha", keys, _doc({"syn-1": _entry()})))
    assert any("resolved_by" in e for e in validate_resolutions(
        "sha", keys, _doc({"syn-0": _entry(resolved_by="  ")})))
    assert any("rationale" in e for e in validate_resolutions(
        "sha", keys, _doc({"syn-0": _entry(rationale="")})))
    bad_date = _doc({"syn-0": _entry(decided_at="12/12/2026")})
    assert any("decided_at" in e
               for e in validate_resolutions("sha", keys, bad_date))
    bad_checks = _doc({"syn-0": _entry(
        checks={"P1": True, "P2": "yes", "P3": True})})
    assert any("P2" in e
               for e in validate_resolutions("sha", keys, bad_checks))
    both = _entry(verdict="unauditable")
    assert any("carry no checks" in e for e in
               validate_resolutions(
                   "sha", keys, _doc({"syn-0": both})))
    neither = _entry(checks=None)
    del neither["checks"]
    assert any("needs P1" in e for e in validate_resolutions(
        "sha", keys, _doc({"syn-0": neither})))
    # Unauditable without checks is the valid alternative shape.
    clean = _entry(checks=None, verdict="unauditable")
    del clean["checks"]
    assert validate_resolutions(
        "sha", keys, _doc({"syn-0": clean})) == []


# -- merge -----------------------------------------------------------


def test_merge_resolutions_append_idempotent_conflict():
    first = _doc({"syn-0": _entry()})
    assert merge_resolutions(
        _doc({}), first)["resolutions"] == {"syn-0": _entry()}
    # Identical re-merge is idempotent.
    assert merge_resolutions(first, first)["resolutions"] == {
        "syn-0": _entry()}
    # Same key, different content: conflict, never overwrite.
    other = _doc({"syn-0": _entry(
        rationale="a different synthetic rationale")})
    try:
        merge_resolutions(first, other)
    except ValueError as exc:
        assert "conflicting resolution" in str(exc)
    else:
        raise AssertionError("conflict must refuse")
    # Cross-packet merge refused.
    drifted = _doc({"syn-0": _entry()}, packet_sha256="zzz")
    try:
        merge_resolutions(
            _doc({"syn-0": _entry()}, packet_sha256="aaa"),
            drifted)
    except ValueError as exc:
        assert "packet versions" in str(exc)
    else:
        raise AssertionError("cross-packet merge must refuse")


# -- CLI on synthetic packets ----------------------------------------


def _write_json(path, obj):
    path.write_text(json.dumps(obj), encoding="utf-8")
    return path


def _synthetic_dir(tmp_path):
    _write_json(tmp_path / "packet.json", _synthetic_packet())
    _write_json(tmp_path / "alice.json", _synthetic_decisions(
        "syn-alice", {"syn-0": _checks(True, True, True),
                      "syn-1": _checks(True, True, True)}))
    _write_json(tmp_path / "bob.json", _synthetic_decisions(
        "syn-bob", {"syn-0": _checks(True, False, True)}))
    return tmp_path


def test_resolve_cli_dry_run_write_and_rerun(tmp_path):
    d = _synthetic_dir(tmp_path)
    new = _write_json(tmp_path / "new.json",
                      _doc({"syn-0": _entry()}))
    out = tmp_path / "resolutions.json"
    base = [sys.executable, "-m", "tools.mini_review", "resolve",
            str(d / "alice.json"), str(d / "bob.json"),
            "--packet", str(d), "--input", str(new),
            "--out", str(out)]
    dry = subprocess.run(base, capture_output=True, text=True,
                         timeout=60, cwd=str(ROOT))
    assert dry.returncode == 0, dry.stderr
    assert "dry run" in dry.stdout
    assert not out.exists()
    real = subprocess.run(base + ["--write"], capture_output=True,
                          text=True, timeout=60, cwd=str(ROOT))
    assert real.returncode == 0, real.stderr
    assert "merged 1 resolution" in real.stdout
    stored = json.loads(out.read_text(encoding="utf-8"))
    assert stored["schema"] == RESOLUTIONS_SCHEMA
    assert stored["resolutions"]["syn-0"][
        "resolved_by"] == "syn-owner"
    # Idempotent re-merge succeeds.
    again = subprocess.run(base + ["--write"], capture_output=True,
                           text=True, timeout=60, cwd=str(ROOT))
    assert again.returncode == 0, again.stderr


def test_resolve_cli_refuses_invalid_and_conflict(tmp_path):
    d = _synthetic_dir(tmp_path)
    bad = _write_json(tmp_path / "bad.json",
                      _doc({"syn-1": _entry()}))
    out = tmp_path / "resolutions.json"
    base = [sys.executable, "-m", "tools.mini_review", "resolve",
            str(d / "alice.json"), str(d / "bob.json"),
            "--packet", str(d)]
    refused = subprocess.run(
        base + ["--input", str(bad), "--out", str(out)],
        capture_output=True, text=True, timeout=60, cwd=str(ROOT))
    assert refused.returncode == 1
    assert "INVALID" in refused.stdout
    assert not out.exists()
    # Write one resolution, then conflict against it.
    good = _write_json(tmp_path / "good.json",
                       _doc({"syn-0": _entry()}))
    first = subprocess.run(
        base + ["--input", str(good), "--out", str(out),
                "--write"],
        capture_output=True, text=True, timeout=60, cwd=str(ROOT))
    assert first.returncode == 0, first.stderr
    other = _write_json(tmp_path / "other.json",
                        _doc({"syn-0": _entry(
                            rationale="conflicting rationale")}))
    conflict = subprocess.run(
        base + ["--input", str(other), "--out", str(out),
                "--write"],
        capture_output=True, text=True, timeout=60, cwd=str(ROOT))
    assert conflict.returncode == 1
    assert "conflicting resolution" in conflict.stderr


def test_resolve_cli_refuses_poisoned_existing_out(tmp_path):
    d = _synthetic_dir(tmp_path)
    good = _write_json(tmp_path / "good.json",
                       _doc({"syn-0": _entry()}))
    out = tmp_path / "resolutions.json"
    # Pre-existing out file with an entry for a non-disputed key.
    _write_json(out, _doc({"syn-2": _entry()}))
    done = subprocess.run(
        [sys.executable, "-m", "tools.mini_review", "resolve",
         str(d / "alice.json"), str(d / "bob.json"),
         "--packet", str(d), "--input", str(good),
         "--out", str(out), "--write"],
        capture_output=True, text=True, timeout=60, cwd=str(ROOT))
    assert done.returncode == 1
    assert "existing" in done.stdout
    assert "never disputed" in done.stdout
    # The poisoned file is left untouched.
    assert "syn-2" in out.read_text(encoding="utf-8")


def test_resolve_cli_needs_two_reviewers(tmp_path):
    d = _synthetic_dir(tmp_path)
    new = _write_json(tmp_path / "new.json",
                      _doc({"syn-0": _entry()}))
    done = subprocess.run(
        [sys.executable, "-m", "tools.mini_review", "resolve",
         str(d / "alice.json"), "--packet", str(d),
         "--input", str(new), "--out", str(tmp_path / "r.json")],
        capture_output=True, text=True, timeout=60, cwd=str(ROOT))
    assert done.returncode == 1
    assert "no consensus" in done.stderr


# -- status error path + hygiene -------------------------------------


def test_audit_status_reports_unreadable_decisions(tmp_path):
    d = _synthetic_dir(tmp_path)
    report = audit_status(
        d / "packet.json", [tmp_path / "missing.json"])
    assert report["episodes"] == 3
    row = report["reviewers"][0]
    assert row["recorded"] == 0
    assert row["reviewer"] is None
    assert any("unreadable" in e for e in row["errors"])


def test_consensus_path_never_mentions_answer_key():
    adjud = (ROOT / "tools" / "adjudication.py").read_text(
        encoding="utf-8")
    assert "answer-key" not in adjud
    assert "answer_key" not in adjud
    referrers = sorted(
        p.name for p in (ROOT / "tools").glob("*.py")
        if "answer-key" in p.read_text(encoding="utf-8"))
    # Only the packet builder (which WRITES the split) may name it.
    assert referrers == ["mini_review.py"]


# -- real packet integrity (read-only pins) ---------------------------


def _sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_real_packet_byte_stable_and_still_zero():
    assert _sha256(PACKET_DIR / "packet.json") == PACKET_SHA256
    report = audit_status(
        PACKET_DIR / "packet.json", [PACKET_DIR / "decisions.json"])
    assert report["packet_sha256"] == PACKET_SHA256
    assert report["episodes"] == 184
    assert report["reviewers"][0]["recorded"] == 0
    assert report["reviewers"][0]["reviewer"] is None


def test_answer_key_preserved_hash_only():
    # Hash comparison only: the key is never parsed, scored, or
    # unblinded by this suite.
    assert _sha256(PACKET_DIR / "answer-key.json") == \
        ANSWER_KEY_SHA256
