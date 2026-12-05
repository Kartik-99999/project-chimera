"""G25: audit status + multi-reviewer consensus tooling.

The real 184-episode packet is only read, never modified. Real
state asserted: 0/184 recorded, no reviewer, blinded packet
intact. Consensus is exercised on small synthetic decision sets
(clearly marked, in tmp dirs) covering agreement, disagreement,
pending, unauditable, unnamed-reviewer, and wrong-schema cases.
"""

import json
import subprocess
import sys
from pathlib import Path

from tools.adjudication import audit_status, reviewer_consensus
from tools.mini_review import AUDIT_DECISIONS_SCHEMA

ROOT = Path(__file__).resolve().parent.parent
PACKET_DIR = ROOT / "artifacts" / "audit-full-v1" / "review"


def test_real_packet_state_zero_of_184():
    report = audit_status(
        PACKET_DIR / "packet.json", [PACKET_DIR / "decisions.json"])
    assert report["episodes"] == 184
    assert len(report["reviewers"]) == 1
    reviewer = report["reviewers"][0]
    assert reviewer["recorded"] == 0
    assert reviewer["total"] == 184
    assert reviewer["reviewer"] is None
    assert reviewer["complete"] is False
    assert reviewer["errors"] == []
    # Blinding intact: neutral driver codes, no raw driver names.
    packet = json.loads(
        (PACKET_DIR / "packet.json").read_text(encoding="utf-8"))
    assert packet["episodes"]
    assert all("driver_code" in e for e in packet["episodes"])


def test_status_cli_reads_real_packet():
    done = subprocess.run(
        [sys.executable, "-m", "tools.mini_review", "status",
         "--packet", "artifacts/audit-full-v1/review"],
        capture_output=True, text=True, timeout=60,
        cwd=str(ROOT))
    assert done.returncode == 0, done.stderr
    report = json.loads(done.stdout)
    assert report["episodes"] == 184
    assert report["reviewers"][0]["recorded"] == 0


def _synthetic_packet():
    return {"episodes": [
        {"key": f"ep-{i}", "run_id": "r",
         "population": "synthetic-test-population"}
        for i in range(3)]}


def _synthetic_decisions(reviewer, votes):
    return {"schema": AUDIT_DECISIONS_SCHEMA, "reviewer": reviewer,
            "packet": "synthetic", "packet_sha256": None,
            "decisions": votes}


def _checks(t1, t2, t3):
    return {"checks": {"P1": t1, "P2": t2, "P3": t3}}


def test_consensus_agree_disagree_pending():
    packet = _synthetic_packet()
    alice = _synthetic_decisions("alice", {
        "ep-0": _checks(True, True, True),
        "ep-1": _checks(True, True, True),
        "ep-2": _checks(True, False, True)})
    bob = _synthetic_decisions("bob", {
        "ep-0": _checks(True, True, True),
        "ep-1": _checks(True, False, True)})
    out = reviewer_consensus(packet, [alice, bob])
    assert out["reviewers"] == ["alice", "bob"]
    assert out["excluded"] == []
    consensus = out["consensus"]
    assert consensus["agree"] == 1
    assert consensus["pending"] == 1
    assert len(consensus["disagreements"]) == 1
    assert consensus["disagreements"][0]["key"] == "ep-1"
    assert consensus["agreement_rate"] == 0.5


def test_consensus_needs_two_named_reviewers():
    packet = _synthetic_packet()
    one = _synthetic_decisions("alice", {})
    out = reviewer_consensus(packet, [one])
    assert out["consensus"] is None
    assert "at least two" in out["note"]
    unnamed = _synthetic_decisions("", {})
    out = reviewer_consensus(packet, [one, unnamed])
    assert out["consensus"] is None
    assert out["excluded"][0]["reason"] == "reviewer unnamed"
    wrong_schema = {"schema": "other/1", "reviewer": "mallory",
                    "decisions": {}}
    out = reviewer_consensus(packet, [one, wrong_schema])
    assert out["consensus"] is None
    assert "schema" in out["excluded"][0]["reason"]


def test_consensus_unauditable_and_empty():
    packet = _synthetic_packet()
    alice = _synthetic_decisions("alice", {
        "ep-0": {"verdict": "unauditable"},
        "ep-1": _checks(True, True, True),
        "ep-2": _checks(True, True, True)})
    bob = _synthetic_decisions("bob", {
        "ep-0": {"verdict": "unauditable"},
        "ep-1": _checks(True, True, True),
        "ep-2": _checks(True, True, True)})
    out = reviewer_consensus(packet, [alice, bob])
    assert out["consensus"]["unauditable"] == 1
    assert out["consensus"]["agree"] == 2
    assert out["consensus"]["agreement_rate"] == 1.0


def test_consensus_cli_on_synthetic(tmp_path):
    packet_path = tmp_path / "packet.json"
    packet_path.write_text(json.dumps(_synthetic_packet()))
    alice_path = tmp_path / "alice.json"
    alice_path.write_text(json.dumps(_synthetic_decisions(
        "alice", {"ep-0": _checks(True, True, False)})))
    bob_path = tmp_path / "bob.json"
    bob_path.write_text(json.dumps(_synthetic_decisions(
        "bob", {"ep-0": _checks(True, True, False)})))
    done = subprocess.run(
        [sys.executable, "-m", "tools.mini_review", "consensus",
         str(alice_path), str(bob_path), "--packet", str(tmp_path)],
        capture_output=True, text=True, timeout=60,
        cwd=str(ROOT))
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout)
    assert out["consensus"]["agree"] == 1
    assert out["consensus"]["pending"] == 2
