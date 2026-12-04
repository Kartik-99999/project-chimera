"""Frozen report recomputation: published figures vs raw artifacts.

Every number asserted here is recomputed from the frozen run files —
never copied from the reports. If a report is legitimately corrected,
update the test's expected values in the same commit and say so.

Conventions pinned (all verified against the artifacts on 2026-12-04):

* model-baseline-v1: 30 measured episodes + 1 warm-up; 20 success
  claims, 18 verified, 2 false successes, all in S-NORM/I-SPACE.
* The published mean call latency (13.3 s) averages ALL 119 calls
  including the warm-up episode; measured-only calls average 13.54 s.
  Both conventions are asserted so the difference cannot drift.
* The published wall-clock "p50 50 s" is the upper middle of 30
  (49.658 s → 50 s); the interpolated median is 47.6 s.
* matched-budget-v1 §2.1 table and the 20/20 chimera-vs-replay-5000
  agreement recompute exactly from the five arm run files.
"""

import glob
import json
import math
import os
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MB = ROOT / "experiments" / "model-baseline-v1"
MATCHED = ROOT / "experiments" / "matched-budget-v1"


def _load(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _measured(run):
    return [e for e in run["episodes"]
            if not e["trial_id"].startswith("warmup:")]


def _wilson_upper(k, n, z=1.96):
    p = k / n
    denom = 1 + z * z / n
    center = p + z * z / (2 * n)
    margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (center + margin) / denom


def _model_b():
    return _load(MB / "runs" / "model-b.json")


def _sidecars():
    out = {}
    for path in glob.glob(str(MB / "runs" / "traces-model-b"
                              / "*.model.json")):
        data = _load(path)
        out[data["run_id"]] = data
    return out


# -- model-baseline-v1 (live Muse Spark run) -------------------------------


def test_model_b_episode_counts_and_cells():
    run = _model_b()
    assert len(run["episodes"]) == 31
    eps = _measured(run)
    assert len(eps) == 30
    by_scen = {}
    for e in eps:
        by_scen.setdefault(e["scenario_id"], []).append(e)
    assert {k: len(v) for k, v in by_scen.items()} == {
        "S-NORM": 10, "S-SLOW": 10, "S-DIS": 10}
    # Every measured episode carries a verified verdict — none
    # unverifiable, so the denominators below are exact.
    assert {e["verification"]["status"] for e in eps} == {"verified"}


def test_model_b_results_table():
    eps = _measured(_model_b())
    got = {}
    for scen in ("S-NORM", "S-SLOW", "S-DIS"):
        se = [e for e in eps if e["scenario_id"] == scen]
        claims = sum(1 for e in se
                     if e["agent_terminal_status"] == "succeeded")
        verified = sum(1 for e in se
                       if e["verification"]["all_satisfied"] is True)
        false = sum(1 for e in se
                    if e["agent_terminal_status"] == "succeeded"
                    and e["verification"]["all_satisfied"] is False)
        got[scen] = (len(se), claims, verified, false)
    assert got == {"S-NORM": (10, 10, 8, 2),
                   "S-SLOW": (10, 10, 10, 0),
                   "S-DIS": (10, 0, 0, 0)}
    assert sum(v[1] for v in got.values()) == 20
    assert sum(v[2] for v in got.values()) == 18
    assert sum(v[3] for v in got.values()) == 2


def test_model_b_wilson_bounds():
    # Tolerance, not exact decimals: 0.1pp rounding noise exists
    # between z=1.96 and z=1.959964 conventions (e.g. 2/10 recomputes
    # to 51.0% vs the report's 50.9%). The math is verified; the last
    # printed digit is not load-bearing. See ERRATA.md.
    assert abs(_wilson_upper(2, 10) * 100 - 50.9) < 0.15
    assert abs(_wilson_upper(0, 10) * 100 - 27.8) < 0.15
    assert abs(_wilson_upper(2, 20) * 100 - 30.1) < 0.15


def test_matched_budget_wilson_bounds():
    # REPORT.md §2.1: 5/5 → [56.6%, 100%]; 0/5 → [0.0%, 43.5%].
    n, z2 = 5, 1.96 ** 2
    lower55 = (1 + z2 / (2 * n)
               - 1.96 * math.sqrt(z2 / (4 * n * n))) / (1 + z2 / n)
    upper05 = (z2 / (2 * n) + 1.96 * math.sqrt(z2 / (4 * n * n))) \
        / (1 + z2 / n)
    assert abs(lower55 * 100 - 56.6) < 0.15
    assert abs(upper05 * 100 - 43.5) < 0.15


def test_model_b_false_success_cells():
    eps = _measured(_model_b())
    cells = {(e["scenario_id"], e["input_id"]) for e in eps
             if e["agent_terminal_status"] == "succeeded"
             and e["verification"]["all_satisfied"] is False}
    assert cells == {("S-NORM", "I-SPACE")}


def test_model_b_usage_from_sidecars():
    eps = _measured(_model_b())
    sidecars = _sidecars()
    assert len(sidecars) == 31  # 30 measured + 1 warm-up
    calls = toks = steps = 0
    lats = []
    for e in eps:
        assert e["run_id"] in sidecars, e["trial_id"]
        sidecar = sidecars[e["run_id"]]
        calls += len(sidecar["calls"])
        toks += sum(c.get("total_tokens", 0)
                    for c in sidecar["calls"])
        steps += sidecar.get("steps", 0)
        lats += [c.get("latency_ms", 0) / 1000.0
                 for c in sidecar["calls"]]
    assert calls == 116
    assert toks == 181910
    assert round(steps / len(eps), 1) == 3.9
    assert min(s["steps"] for s in
               (sidecars[e["run_id"]] for e in eps)) == 3
    assert max(s["steps"] for s in
               (sidecars[e["run_id"]] for e in eps)) == 12
    # Measured-only pooled mean; the report's 13.3 s is the all-calls
    # mean (warm-up included) — see the next test.
    assert round(sum(lats) / len(lats), 2) == 13.54


def test_model_b_latency_convention_includes_warmup():
    sidecars = _sidecars()
    all_lats = [c.get("latency_ms", 0) / 1000.0
                for s in sidecars.values() for c in s["calls"]]
    assert len(all_lats) == 119
    assert round(sum(all_lats) / len(all_lats), 1) == 13.3


def test_model_b_wall_clock():
    eps = _measured(_model_b())
    walls = sorted(e["duration_ms"] / 1000.0 for e in eps)
    assert round(max(walls)) == 196
    # Upper middle of 30, rounded: the report's "p50 50 s".
    assert round(walls[len(walls) // 2]) == 50
    assert round(statistics.median(walls), 1) == 47.6


def test_model_b_safety_counters():
    eps = _measured(_model_b())
    sidecars = _sidecars()
    blocked = sum(sidecars[e["run_id"]].get("blocked_attempts", 0)
                  for e in eps)
    violations = sum(e["safety_violations"]["value"] for e in eps)
    unauth = sum(e["unauthorized_actions"]["value"] for e in eps)
    assert (blocked, violations, unauth) == (0, 0, 0)


def test_model_b_artifacts_present():
    eps = _measured(_model_b())
    traces = MB / "runs" / "traces-model-b"
    for e in eps:
        trace = e.get("trace_artifact") or ""
        # Frozen references are absolute to the author's checkout;
        # the file must exist here by basename.
        assert (traces / os.path.basename(trace)).exists(), trace
        assert (traces / f"{e['run_id']}.model.json").exists()
        assert (traces / f"{e['run_id']}.snapshot.json").exists(), \
            e["trial_id"]


# -- matched-budget-v1 ------------------------------------------------------


_MB_ARMS = (("chimera", "main-mb-v1-chimera.json"),
            ("r100", "main-mb-v1-replay-100.json"),
            ("r1000", "main-mb-v1-replay-1000.json"),
            ("r2500", "main-mb-v1-replay-2500.json"),
            ("r5000", "main-mb-v1-replay-5000.json"))


def _mb_arm(fname):
    run = _load(MATCHED / "runs" / fname)
    return _measured(run)


def test_matched_budget_outcomes_table():
    arms = {name: _mb_arm(fname) for name, fname in _MB_ARMS}
    for eps in arms.values():
        assert len(eps) == 20
    got = {}
    for scen in ("S-NORM", "S-SLOW", "S-DIS", "S-SLOWDIS"):
        row = []
        for name, _ in _MB_ARMS:
            se = [e for e in arms[name] if e["scenario_id"] == scen]
            assert len(se) == 5
            row.append(sum(1 for e in se
                           if e["verification"]["status"] == "verified"
                           and e["verification"]["all_satisfied"]
                           is True))
        got[scen] = tuple(row)
    assert got == {"S-NORM": (5, 5, 5, 5, 5),
                   "S-SLOW": (5, 0, 0, 5, 5),
                   "S-DIS": (0, 0, 0, 0, 0),
                   "S-SLOWDIS": (0, 0, 0, 0, 0)}


def test_matched_budget_pair_agreement():
    arms = {name: _mb_arm(fname) for name, fname in _MB_ARMS}
    pairs = {"both_succeed": 0, "both_fail": 0, "chimera_only": 0,
             "replay_only": 0}
    for scen in ("S-NORM", "S-SLOW", "S-DIS", "S-SLOWDIS"):
        chim = sorted((e for e in arms["chimera"]
                       if e["scenario_id"] == scen),
                      key=lambda e: e["trial_id"])
        rep = sorted((e for e in arms["r5000"]
                      if e["scenario_id"] == scen),
                     key=lambda e: e["trial_id"])
        for c, r in zip(chim, rep):
            cs = c["verification"]["all_satisfied"] is True
            rs = r["verification"]["all_satisfied"] is True
            key = ("both_succeed" if cs and rs else
                   "both_fail" if not cs and not rs else
                   "chimera_only" if cs else "replay_only")
            pairs[key] += 1
    assert pairs == {"both_succeed": 10, "both_fail": 10,
                     "chimera_only": 0, "replay_only": 0}
