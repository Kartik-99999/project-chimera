#!/usr/bin/env python3
"""Recompute Chimera experiment summaries from frozen raw artifacts.

This script intentionally does not import the project's analyzers. It
reads their JSON inputs, calculates classification/outcome/paired metrics
with the standard library, and records manifest/revision/timestamp checks.
It writes only review/evidence/recomputed-metrics.json.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import statistics
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "review" / "evidence" / "recomputed-metrics.json"
CONTRACT_RUNS = {
    "v1-superseded": Path(
        "experiments/contracts-accuracy-v1/runs/20261204T160118Z/run.json"),
    "v1-final": Path(
        "experiments/contracts-accuracy-v1/runs/20261204T160143Z/run.json"),
    "v2": Path(
        "experiments/contracts-accuracy-v2/runs/20261204T164410Z/run.json"),
    "v3": Path(
        "experiments/contracts-accuracy-v3/runs/20261204T170956Z/run.json"),
    "v4": Path(
        "experiments/contracts-accuracy-v4/runs/20261204T174012Z/run.json"),
}
CONTRACT_DIRS = {
    "v1-superseded": Path("experiments/contracts-accuracy-v1"),
    "v1-final": Path("experiments/contracts-accuracy-v1"),
    "v2": Path("experiments/contracts-accuracy-v2"),
    "v3": Path("experiments/contracts-accuracy-v3"),
    "v4": Path("experiments/contracts-accuracy-v4"),
}
ARMS = [
    "mb-v1-chimera",
    "mb-v1-replay-100",
    "mb-v1-replay-1000",
    "mb-v1-replay-2500",
    "mb-v1-replay-5000",
]
SCENARIOS = ["S-NORM", "S-SLOW", "S-DIS", "S-SLOWDIS"]


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def canonical_json_sha256(path: Path) -> str:
    value = read_json(path)
    canonical = json.dumps(value, sort_keys=True, separators=(",", ":"),
                           ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def git_text(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=ROOT, check=True, capture_output=True,
        text=True).stdout.strip()


def revision_time(sha: str) -> str:
    return git_text("show", "-s", "--format=%cI", sha)


def timestamp(value: str) -> datetime:
    if len(value) == 16 and "T" in value:
        return datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(
            tzinfo=timezone.utc)
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def verify_provenance(run: Dict[str, Any], manifest: Path,
                      run_path: Path) -> Dict[str, Any]:
    revision = run.get("code_revision", "")
    started = run.get("started_at", "")
    try:
        rev_time = revision_time(revision)
        revision_exists = True
        revision_precedes_run = timestamp(rev_time) <= timestamp(started)
    except (subprocess.CalledProcessError, ValueError):
        rev_time = None
        revision_exists = False
        revision_precedes_run = False
    manifest_hash = sha256(ROOT / manifest)
    return {
        "run_file": run_path.as_posix(),
        "run_timestamp_matches_directory": (
            run_path.parent.name == started if len(started) == 16 else None),
        "manifest": manifest.as_posix(),
        "manifest_sha256_recorded": run.get("manifest_sha256"),
        "manifest_sha256_recomputed": manifest_hash,
        "manifest_hash_matches": run.get("manifest_sha256") == manifest_hash,
        "code_revision": revision,
        "code_revision_exists": revision_exists,
        "code_revision_time": rev_time,
        "code_revision_precedes_run": revision_precedes_run,
        "started_at": started,
        "environment": run.get("environment", {}),
    }


def flag_from_contract(row: Dict[str, Any]) -> Any:
    live = row["live"]
    if live.get("status") != "verified":
        return None
    if row.get("claim") != "success":
        return False
    if live.get("all_satisfied") is False:
        return True
    if live.get("all_satisfied") is True:
        return False
    return None


def contract_summary(name: str, rel_run: Path) -> Dict[str, Any]:
    run = read_json(ROOT / rel_run)
    rel_manifest = CONTRACT_DIRS[name] / "manifest.json"
    rows = run["conditions"]
    decisive = [r for r in rows if r.get("label") != "unavailable"]
    expected_flags = [r for r in decisive if r.get("label") == "flag"]
    found_flags = [r for r in decisive if flag_from_contract(r) is True]
    matched = sum(flag_from_contract(r) is (r.get("label") == "flag")
                  for r in decisive)
    unavailable = [r for r in rows if r.get("label") == "unavailable"]
    h4_loose = 0
    h4_full = 0
    absolute_replay_refs = 0
    snapshot_keys: Dict[str, int] = {}
    for row in rows:
        live = row["live"]
        replay = row["replay"]
        live_checks = [(c.get("check_id"), c.get("satisfied"))
                       for c in live.get("checks", [])]
        replay_checks = [(c.get("check_id"), c.get("satisfied"))
                         for c in replay.get("checks", [])]
        loose = (live.get("status") == replay.get("status")
                 and live.get("all_satisfied") == replay.get("all_satisfied")
                 and live_checks == replay_checks)
        h4_loose += int(loose)
        full_keys = ("contract", "contract_version", "status",
                     "all_satisfied", "checks", "unavailable_reason")
        full = all(live.get(k) == replay.get(k) for k in full_keys)
        h4_full += int(full)
        absolute_replay_refs += int(
            Path(replay.get("snapshot_ref", "")).is_absolute())
        snap_rel = ROOT / rel_run.parent / "snapshots" / (
            f"cond-{row['id']}.snapshot.json")
        if snap_rel.exists():
            keys = ",".join(sorted(read_json(snap_rel).keys()))
            snapshot_keys[keys] = snapshot_keys.get(keys, 0) + 1

    return {
        "provenance": verify_provenance(run, rel_manifest, rel_run),
        "conditions": len(rows),
        "decisive_conditions": len(decisive),
        "expected_flags": len(expected_flags),
        "recomputed_flags": len(found_flags),
        "condition_labels_matching_recomputed_classifier": matched,
        "unavailable_conditions": len(unavailable),
        "unavailable_all_unclassified": all(
            flag_from_contract(r) is None for r in unavailable),
        "reported_replay_agreement": f"{h4_loose}/{len(rows)}",
        "full_check_payload_agreement_excluding_path": f"{h4_full}/{len(rows)}",
        "absolute_replay_snapshot_references": absolute_replay_refs,
        "snapshot_key_shapes": snapshot_keys,
        "result_labels": {r["id"]: r.get("label") for r in rows},
    }


def verifier_summary() -> Dict[str, Any]:
    run_path = Path(
        "experiments/verifier-accuracy-v1/runs/20261204T155119Z/run.json")
    run = read_json(ROOT / run_path)
    manifest_path = Path("experiments/verifier-accuracy-v1/manifest.json")
    manifest = read_json(ROOT / manifest_path)
    fixture_checks = {}
    for filename, wanted in manifest.get("fixtures_sha256", {}).items():
        actual = sha256(ROOT / "experiments/verifier-accuracy-v1"
                        / "fixtures" / filename)
        fixture_checks[filename] = {"matches": actual == wanted,
                                    "recorded": wanted,
                                    "recomputed": actual}
    rows = run["conditions"]
    decisive = [r for r in rows if r.get("label") not in ("unavailable",)]
    flags = [r for r in decisive if r.get("flagged") is True]
    expected = [r for r in decisive if r.get("label") == "flag"]
    label_matches = sum(
        r.get("flagged") is (r.get("label") == "flag") for r in decisive)
    return {
        "provenance": verify_provenance(run, manifest_path, run_path),
        "conditions": len(rows),
        "browser_leg_conditions": sum(
            r.get("leg") == "browser" for r in rows),
        "constructed_evidence_conditions": sum(
            r.get("leg") != "browser" for r in rows),
        "recomputed_flags": len(flags),
        "expected_flags": len(expected),
        "condition_labels_matching_recorded_classifier": label_matches,
        "unavailable_conditions": sum(
            r.get("evidence_status") == "unavailable" for r in rows),
        "fixture_hashes": fixture_checks,
    }


def wilson(k: int, n: int, z: float = 1.96) -> List[float]:
    if n <= 0:
        return []
    d = 1 + z * z / n
    center = (k / n + z * z / (2 * n)) / d
    spread = z * math.sqrt(
        (k / n) * (1 - k / n) / n + z * z / (4 * n * n)) / d
    return [round(max(0.0, center - spread), 4),
            round(min(1.0, center + spread), 4)]


def measured(run: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [e for e in run.get("episodes", [])
            if not str(e.get("trial_id", "")).startswith("warmup:")]


def outcome_table(run: Dict[str, Any]) -> Dict[str, Dict[str, int]]:
    table = {}
    for scenario in SCENARIOS:
        cells = [e for e in measured(run)
                 if e.get("scenario_id") == scenario]
        table[scenario] = {
            "succeeded": sum(e.get("outcome") == "succeeded" for e in cells),
            "failed": sum(e.get("outcome") == "failed" for e in cells),
            "n": len(cells),
        }
    return table


def episode_tuple(e: Dict[str, Any]) -> Tuple[Any, ...]:
    verification = e.get("verification") or {}
    return (
        e.get("scenario_id"), e.get("trial_id"), e.get("outcome"),
        e.get("agent_terminal_status"), verification.get("status"),
        verification.get("all_satisfied"),
    )


def matched_budget_summary() -> Dict[str, Any]:
    run_dir = Path("experiments/matched-budget-v1/runs")
    manifest_path = Path("experiments/matched-budget-v1/manifest-mb-v1.json")
    manifest_hash = canonical_json_sha256(ROOT / manifest_path)
    pilot_manifest_path = Path(
        "experiments/matched-budget-v1/manifest-mb-v1-pilot.json")
    pilot_manifest_hash = canonical_json_sha256(ROOT / pilot_manifest_path)
    results = read_json(ROOT / "experiments/matched-budget-v1/RESULTS.json")
    runs = {arm: read_json(ROOT / run_dir / f"main-{arm}.json")
            for arm in ARMS}
    arms = {}
    for arm, run in runs.items():
        eps = measured(run)
        durations = sorted(int(e["duration_ms"]) for e in eps)
        counts = outcome_table(run)
        succeeded = sum(counts[s]["succeeded"] for s in SCENARIOS)
        reported = results["arms"][arm]
        arms[arm] = {
            "n_measured": len(eps),
            "succeeded": succeeded,
            "failed": len(eps) - succeeded,
            "outcomes_by_scenario": counts,
            "recorded_manifest_hash_matches": (
                run.get("manifest_sha256") == manifest_hash),
            "recorded_git_revision": run.get("code_revision"),
            "agent_version": run.get("agent_version"),
            "started_at": run.get("started_at"),
            "completed_at": run.get("completed_at"),
            "environment": run.get("environment", {}),
            "durations_ms": {
                "min": durations[0],
                "nearest_rank_p50_reported": durations[math.ceil(.50 * len(durations)) - 1],
                "conventional_median": statistics.median(durations),
                "nearest_rank_p95": durations[math.ceil(.95 * len(durations)) - 1],
                "max": durations[-1],
                "stored_p50_matches_nearest_rank": (
                    reported["durations_ms"]["p50"]
                    == durations[math.ceil(.50 * len(durations)) - 1]),
                "stored_p50_matches_conventional_median": (
                    reported["durations_ms"]["p50"]
                    == statistics.median(durations)),
            },
            "wilson95_by_scenario": {
                s: wilson(counts[s]["succeeded"], counts[s]["n"])
                for s in SCENARIOS
            },
        }

    chimera = {(e["scenario_id"], e["trial_id"]): e
               for e in measured(runs["mb-v1-chimera"])}
    replay = {(e["scenario_id"], e["trial_id"]): e
              for e in measured(runs["mb-v1-replay-5000"])}
    pairs = {"both_succeed": 0, "both_fail": 0,
             "chimera_only": 0, "replay_only": 0}
    if set(chimera) != set(replay):
        raise ValueError("matched arms do not have identical pair keys")
    for key in chimera:
        c_ok = chimera[key].get("outcome") == "succeeded"
        r_ok = replay[key].get("outcome") == "succeeded"
        cell = ("both_succeed" if c_ok and r_ok else
                "both_fail" if not c_ok and not r_ok else
                "chimera_only" if c_ok else "replay_only")
        pairs[cell] += 1

    pilot_dir = Path(
        "experiments/repro-mb-v1-pilot/runs/20261204T170201Z")
    pilot_meta = read_json(ROOT / pilot_dir / "meta.json")
    pilot_pairs = {}
    for arm in ARMS:
        original_path = run_dir / f"pilot-{arm}.json"
        reproduction_name = arm.removeprefix("mb-v1-")
        reproduction_path = pilot_dir / f"repro-pilot-{reproduction_name}.json"
        original = read_json(ROOT / original_path)
        reproduction = read_json(ROOT / reproduction_path)
        old = {episode_tuple(e) for e in measured(original)}
        new = {episode_tuple(e) for e in measured(reproduction)}
        pilot_pairs[arm] = {
            "original_measured": len(measured(original)),
            "stored_reproduction_measured": len(measured(reproduction)),
            "tuple_matches": len(old & new),
            "tuple_match_count": len(old) == len(new) == len(old & new),
            "frozen_manifest_hash_matches": (
                reproduction.get("manifest_sha256") == pilot_manifest_hash),
            "stored_original_manifest_hash_matches": (
                original.get("manifest_sha256") == pilot_manifest_hash),
        }
    return {
        "manifest_sha256": manifest_hash,
        "pilot_manifest_sha256": pilot_manifest_hash,
        "pilot_reproduction_metadata": {
            "file": (pilot_dir / "meta.json").as_posix(),
            "frozen_manifest_sha256_recorded": pilot_meta.get(
                "frozen_manifest_sha256"),
            "frozen_manifest_sha256_recomputed": sha256(
                ROOT / "experiments/matched-budget-v1/manifest-mb-v1-pilot.json"),
            "manifest_hash_matches": pilot_meta.get(
                "frozen_manifest_sha256") == sha256(
                    ROOT / "experiments/matched-budget-v1/manifest-mb-v1-pilot.json"),
            "code_revision": pilot_meta.get("code_revision"),
            "environment": pilot_meta.get("environment", {}),
            "started_at": pilot_meta.get("started_at"),
        },
        "arms": arms,
        "chimera_vs_replay_5000_pairs": pairs,
        "stored_pilot_reproduction": pilot_pairs,
    }


def main() -> None:
    data = {
        "audit_target_commit": git_text("rev-parse", "HEAD"),
        "contracts_accuracy": {
            name: contract_summary(name, path)
            for name, path in CONTRACT_RUNS.items()
        },
        "verifier_accuracy_v1": verifier_summary(),
        "matched_budget_v1": matched_budget_summary(),
        "api_credentials_present": {
            name: bool(os.environ.get(name))
            for name in ("MODEL_API_KEY", "OPENAI_API_KEY",
                         "ANTHROPIC_API_KEY", "GEMINI_API_KEY")
        },
        "limitations": [
            "This script recomputes stored summaries; it does not prove "
            "that historical API or browser calls occurred.",
            "Stored pilot comparisons compare two committed artifact sets; "
            "they are not fresh pilot executions.",
        ],
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n",
                   encoding="utf-8")
    print(OUT.relative_to(ROOT))
    print(json.dumps(data, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
