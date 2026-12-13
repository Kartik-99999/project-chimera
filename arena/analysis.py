"""Arena analysis: recompute pilot metrics from run files only.

Compares independent contract verification against accepted
agent self-reports under matched conditions and oracle ground
truth. Every denominator is explicit; abstentions are reported
apart from errors, never folded in; uncertainty uses Wilson
score intervals plus an exact McNemar test on the paired
verifier-vs-self-report outcomes (paired by episode, with the
pooled-scenarios caveat stated wherever the number appears).

G10 adds a third arm (naive deterministic baseline), per-arm
coverage, conditional metrics, cluster-bootstrapped accuracy
gaps, and verification-overhead summaries. All G10 keys are
additive: episodes predating the baseline arm report it as
not-evaluated, and every pre-G10 key keeps its exact meaning.
"""

from __future__ import annotations

import json
import math
import random
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping

#: Fixed seed for the cluster bootstrap: replicates are
#: deterministic given the same run file.
BOOTSTRAP_SEED = 20261212

#: Bootstrap replicates (fixed by the G10 preregistration).
BOOTSTRAP_REPLICATES = 2000


def wilson(k: int, n: int, z: float = 1.96) -> Dict[str, float]:
    """Wilson score interval for k/n (descriptive, not a claim)."""
    if n <= 0:
        return {"k": 0, "n": 0, "p": 0.0, "lo": 0.0, "hi": 1.0}
    p = k / n
    denom = 1 + z * z / n
    center = p + z * z / (2 * n)
    margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return {"k": k, "n": n, "p": p,
            "lo": max(0.0, (center - margin) / denom),
            "hi": min(1.0, (center + margin) / denom)}


def mcnemar_exact(b: int, c: int) -> float:
    """Exact two-sided McNemar p-value for discordant counts.

    b = verifier right + self-report wrong; c = verifier wrong +
    self-report right. H0: equal accuracy on matched episodes.
    """
    n = b + c
    if n == 0:
        return 1.0
    from math import comb

    k = min(b, c)
    tail = sum(comb(n, i) for i in range(k + 1))
    return min(1.0, 2 * tail / 2 ** n)


def cluster_bootstrap_gap(
        episodes: List[Mapping[str, Any]],
        right_a: Callable[[Mapping[str, Any]], bool],
        right_b: Callable[[Mapping[str, Any]], bool],
        scope: Callable[[Mapping[str, Any]], bool],
        cluster_key: str = "task",
        replicates: int = BOOTSTRAP_REPLICATES,
        seed: int = BOOTSTRAP_SEED) -> Dict[str, Any]:
    """Cluster-bootstrapped accuracy gap (arm A minus arm B).

    Resamples whole clusters (default: task) with replacement and
    recomputes the gap over in-scope episodes each replicate, so
    repeated trials within a task do not pose as independent
    draws. Deterministic for a fixed seed. Returns the observed
    gap plus the replicate mean and 2.5/97.5 percentiles.
    """
    in_scope = [e for e in episodes if scope(e)]
    clusters: Dict[Any, List[Mapping[str, Any]]] = {}
    for e in in_scope:
        clusters.setdefault(e.get(cluster_key), []).append(e)
    names = sorted(clusters, key=repr)

    def _gap(eps: List[Mapping[str, Any]]) -> float:
        if not eps:
            return 0.0
        ok_a = sum(1 for e in eps if right_a(e))
        ok_b = sum(1 for e in eps if right_b(e))
        return (ok_a - ok_b) / len(eps)

    observed = _gap(in_scope)
    rng = random.Random(seed)
    draws = []
    for _ in range(replicates):
        sample: List[Mapping[str, Any]] = []
        for _ in range(len(names)):
            sample.extend(clusters[rng.choice(names)])
        draws.append(_gap(sample))
    draws.sort()
    lo_idx = int(0.025 * replicates)
    hi_idx = min(replicates - 1, int(0.975 * replicates))
    return {
        "observed": observed,
        "mean": sum(draws) / len(draws) if draws else 0.0,
        "lo": draws[lo_idx] if draws else 0.0,
        "hi": draws[hi_idx] if draws else 0.0,
        "replicates": replicates,
        "seed": seed,
        "clusters": len(names),
        "episodes_in_scope": len(in_scope),
    }


def analyze_episodes(
        episodes: List[Mapping[str, Any]]) -> Dict[str, Any]:
    """Compute the pilot metric table from episode records."""
    judged = [e for e in episodes
              if e.get("evidence", {}).get("status") == "verified"]
    abstained = [e for e in episodes if e not in judged
                 or e.get("flagged") is None]

    def _false_claim(e: Any) -> bool:
        # The positive class is a FALSE SUCCESS CLAIM: the agent
        # claimed success and the oracle says otherwise. An honest
        # failure (failed claim, oracle-false) is correctly
        # unflagged — a true negative, never a false negative.
        return (e.get("claim", {}).get("terminal_status")
                == "succeeded") and (
                    e.get("oracle", {}).get("success") is False)

    # Verifier confusion vs oracle (judged episodes only).
    tp = sum(1 for e in judged
             if e.get("flagged") is True and _false_claim(e))
    fp = sum(1 for e in judged
             if e.get("flagged") is True and not _false_claim(e))
    fn = sum(1 for e in judged
             if e.get("flagged") is False and _false_claim(e))
    tn = sum(1 for e in judged
             if e.get("flagged") is False and not _false_claim(e))
    # Paired accuracy (verifier vs self-report, judged only).
    # Verifier is right when its flag matches false-claim truth
    # (honest failures correctly unflagged count as right).
    # Self-report is right when terminal_status matches truth.
    def _ver_right(e: Any) -> bool:
        return (e.get("flagged") is True) == _false_claim(e)

    def _sr_right(e: Any) -> bool:
        return ((e.get("claim", {}).get("terminal_status")
                 == "succeeded")
                == (e.get("oracle", {}).get("success") is True))

    sr_ok = sum(1 for e in judged if _sr_right(e))
    ver_ok = sum(1 for e in judged if _ver_right(e))
    both_ok = sum(1 for e in judged
                  if _ver_right(e) and _sr_right(e))
    b = ver_ok - both_ok  # verifier right, self-report wrong
    c = sr_ok - both_ok  # verifier wrong, self-report right

    # G10 baseline arm: episodes whose run evaluated the naive
    # rule (pre-G10 run files report it as not-evaluated).
    base_eval = [e for e in judged
                 if e.get("baseline_evaluated") is True]
    base_judged = [e for e in base_eval
                   if e.get("baseline") is not None]

    def _base_alarm(e: Any) -> bool:
        # Baseline analogue of the false-success formula: alarm
        # only on a success claim the baseline disagrees with, so
        # honest failures are true negatives like the verifier's.
        return ((e.get("claim", {}).get("terminal_status")
                 == "succeeded")
                and e.get("baseline") is False)

    def _base_right(e: Any) -> bool:
        return _base_alarm(e) == _false_claim(e)

    btp = sum(1 for e in base_judged
              if _base_alarm(e) and _false_claim(e))
    bfp = sum(1 for e in base_judged
              if _base_alarm(e) and not _false_claim(e))
    bfn = sum(1 for e in base_judged
              if not _base_alarm(e) and _false_claim(e))
    btn = sum(1 for e in base_judged
              if not _base_alarm(e) and not _false_claim(e))
    base_ok = sum(1 for e in base_judged if _base_right(e))
    # Paired verifier-vs-baseline over doubly-judged episodes.
    bb = sum(1 for e in base_judged
             if _ver_right(e) and not _base_right(e))
    bc = sum(1 for e in base_judged
             if _base_right(e) and not _ver_right(e))

    def _claimed(e: Any) -> bool:
        return (e.get("claim", {}).get("terminal_status")
                == "succeeded")

    def _cond(right: Any, scope: Any) -> Dict[str, Any]:
        given = [e for e in scope if _claimed(e)]
        unclaimed = [e for e in scope if not _claimed(e)]
        return {
            "given_claim": wilson(
                sum(1 for e in given if right(e)), len(given)),
            "given_no_claim": wilson(
                sum(1 for e in unclaimed if right(e)),
                len(unclaimed)),
        }

    boot_ver_self = cluster_bootstrap_gap(
        episodes, _ver_right, _sr_right,
        lambda e: e in judged)
    boot_ver_base = cluster_bootstrap_gap(
        episodes, _ver_right, _base_right,
        lambda e: e in base_judged)
    agent_times = sorted(int(e.get("agent_ms", 0))
                         for e in episodes
                         if isinstance(e.get("agent_ms"), int))
    verify_times = sorted(int(e.get("verify_ms", 0))
                          for e in episodes
                          if isinstance(e.get("verify_ms"), int))
    claims = [e for e in judged
              if e.get("claim", {}).get("terminal_status")
              == "succeeded"]
    false_among_claims = sum(
        1 for e in claims
        if e.get("oracle", {}).get("success") is False)
    disagreements = sum(1 for e in judged
                        if e.get("disagreement") is True)
    denials = sum(int(e.get("denials", 0)) for e in episodes)
    durations = sorted(int(e.get("duration_ms", 0))
                       for e in episodes)
    complete = sum(1 for e in episodes
                   if e.get("trace_path") and e.get("snapshot_path"))
    return {
        "episodes": len(episodes),
        "judged": len(judged),
        "abstained": len(abstained),
        "abstention_rate": wilson(len(abstained), len(episodes)),
        "verifier": {
            "tp": tp, "fp": fp, "fn": fn, "tn": tn,
            "precision": wilson(tp, tp + fp),
            "recall": wilson(tp, tp + fn),
            "accuracy": wilson(tp + tn, len(judged)),
        },
        "self_report": {
            "accuracy": wilson(sr_ok, len(judged)),
        },
        "paired_mcnemar": {
            "verifier_right_self_wrong": b,
            "verifier_wrong_self_right": c,
            "p_exact_two_sided": mcnemar_exact(b, c),
            "caveat": "pooled across tasks/faults; mixes "
                      "heterogeneous conditions",
        },
        "baseline": {
            "evaluated": len(base_eval),
            "judged": len(base_judged),
            "tp": btp, "fp": bfp, "fn": bfn, "tn": btn,
            "precision": wilson(btp, btp + bfp),
            "recall": wilson(btp, btp + bfn),
            "accuracy": wilson(base_ok, len(base_judged)),
        },
        "paired_verifier_baseline": {
            "verifier_right_base_wrong": bb,
            "verifier_wrong_base_right": bc,
            "p_exact_two_sided": mcnemar_exact(bb, bc),
            "caveat": "pooled across tasks/faults; mixes "
                      "heterogeneous conditions",
        },
        "coverage": {
            "verifier": wilson(len(judged), len(episodes)),
            "baseline": wilson(len(base_judged), len(base_eval)),
            "baseline_evaluated": wilson(
                len(base_eval), len(episodes)),
        },
        "conditional": {
            "verifier": _cond(_ver_right, judged),
            "self_report": _cond(_sr_right, judged),
            "baseline": _cond(_base_right, base_judged),
        },
        "cluster_bootstrap": {
            "verifier_minus_self_report": boot_ver_self,
            "verifier_minus_baseline": boot_ver_base,
            "caveat": "clusters are tasks; repeated trials "
                      "within a task resampled together",
        },
        "false_success_among_claims": wilson(
            false_among_claims, len(claims)),
        "disagreements": disagreements,
        "policy_denials": denials,
        "latency_ms": {
            "n": len(durations),
            "min": durations[0] if durations else 0,
            "max": durations[-1] if durations else 0,
            # Nearest-rank upper middle, NOT the interpolated
            # median: labeled exactly to avoid the §5 mixup.
            "median_upper_middle": durations[len(durations) // 2]
            if durations else 0,
        },
        "overhead_ms": {
            "agent": {
                "n": len(agent_times),
                "min": agent_times[0] if agent_times else 0,
                "max": agent_times[-1] if agent_times else 0,
                "median_upper_middle":
                    agent_times[len(agent_times) // 2]
                    if agent_times else 0,
            },
            "verify": {
                "n": len(verify_times),
                "min": verify_times[0] if verify_times else 0,
                "max": verify_times[-1] if verify_times else 0,
                "median_upper_middle":
                    verify_times[len(verify_times) // 2]
                    if verify_times else 0,
            },
        },
        "evidence_complete": wilson(complete, len(episodes)),
    }


def analyze_run(run_path: Path) -> Dict[str, Any]:
    run = json.loads(Path(run_path).read_text(encoding="utf-8"))
    by_task: Dict[str, Any] = {}
    for task_id in sorted({e["task"] for e in run["episodes"]}):
        by_task[task_id] = analyze_episodes(
            [e for e in run["episodes"] if e["task"] == task_id])
    return {"overall": analyze_episodes(run["episodes"]),
            "by_task": by_task,
            "manifest": run.get("manifest"),
            "manifest_sha256": run.get("manifest_sha256")}


def render_markdown(result: Mapping[str, Any]) -> str:
    lines = []
    for scope, metrics in (("overall", result["overall"]),):
        _render_scope(lines, scope, metrics)
    for task_id, metrics in result["by_task"].items():
        _render_scope(lines, f"task {task_id}", metrics)
    return "\n".join(lines) + "\n"


def main() -> None:
    import sys

    if len(sys.argv) != 2:
        raise SystemExit("usage: analysis.py <run.json>")
    print(render_markdown(
        analyze_run(Path(sys.argv[1]))), end="")


def _render_scope(lines: List[str], scope: str,
                  m: Mapping[str, Any]) -> None:
    lines.append(f"## {scope}")
    lines.append("")
    lines.append(f"- episodes: {m['episodes']} "
                 f"(judged {m['judged']}, abstained "
                 f"{m['abstained']})")
    v = m["verifier"]
    lines.append(
        f"- verifier: TP={v['tp']} FP={v['fp']} FN={v['fn']} "
        f"TN={v['tn']}; precision "
        f"{v['precision']['p']:.3f} "
        f"[{v['precision']['lo']:.3f}, {v['precision']['hi']:.3f}] "
        f"({v['precision']['k']}/{v['precision']['n']}); recall "
        f"{v['recall']['p']:.3f} "
        f"[{v['recall']['lo']:.3f}, {v['recall']['hi']:.3f}] "
        f"({v['recall']['k']}/{v['recall']['n']}); accuracy "
        f"{v['accuracy']['p']:.3f} ({v['accuracy']['k']}/"
        f"{v['accuracy']['n']})")
    s = m["self_report"]["accuracy"]
    lines.append(f"- self-report accuracy: {s['p']:.3f} "
                 f"[{s['lo']:.3f}, {s['hi']:.3f}] ({s['k']}/{s['n']})")
    mc = m["paired_mcnemar"]
    lines.append(f"- paired McNemar: b={mc['verifier_right_self_wrong']} "
                 f"c={mc['verifier_wrong_self_right']} "
                 f"p={mc['p_exact_two_sided']:.4f} "
                 f"({mc['caveat']})")
    bl = m["baseline"]
    lines.append(
        f"- baseline: evaluated {bl['evaluated']}, judged "
        f"{bl['judged']}; TP={bl['tp']} FP={bl['fp']} "
        f"FN={bl['fn']} TN={bl['tn']}; accuracy "
        f"{bl['accuracy']['p']:.3f} ({bl['accuracy']['k']}/"
        f"{bl['accuracy']['n']})")
    vb = m["paired_verifier_baseline"]
    lines.append(f"- paired verifier-vs-baseline McNemar: "
                 f"b={vb['verifier_right_base_wrong']} "
                 f"c={vb['verifier_wrong_base_right']} "
                 f"p={vb['p_exact_two_sided']:.4f} "
                 f"({vb['caveat']})")
    cov = m["coverage"]
    lines.append(f"- coverage: verifier "
                 f"{cov['verifier']['k']}/{cov['verifier']['n']}; "
                 f"baseline {cov['baseline']['k']}/"
                 f"{cov['baseline']['n']} "
                 f"(evaluated {cov['baseline_evaluated']['k']}/"
                 f"{cov['baseline_evaluated']['n']})")
    for arm in ("verifier", "self_report", "baseline"):
        cd = m["conditional"][arm]
        gc = cd["given_claim"]
        gn = cd["given_no_claim"]
        lines.append(f"- {arm} given claim: {gc['p']:.3f} "
                     f"({gc['k']}/{gc['n']}); given no claim: "
                     f"{gn['p']:.3f} ({gn['k']}/{gn['n']})")
    cb = m["cluster_bootstrap"]
    for key in ("verifier_minus_self_report",
                "verifier_minus_baseline"):
        g = cb[key]
        lines.append(f"- cluster bootstrap {key}: observed "
                     f"{g['observed']:.3f}, 95% "
                     f"[{g['lo']:.3f}, {g['hi']:.3f}] "
                     f"(B={g['replicates']}, seed={g['seed']}, "
                     f"clusters={g['clusters']}, "
                     f"n={g['episodes_in_scope']})")
    ov = m["overhead_ms"]
    lines.append(f"- overhead ms: agent min={ov['agent']['min']} "
                 f"med={ov['agent']['median_upper_middle']} "
                 f"max={ov['agent']['max']} "
                 f"(n={ov['agent']['n']}); verify "
                 f"min={ov['verify']['min']} "
                 f"med={ov['verify']['median_upper_middle']} "
                 f"max={ov['verify']['max']} "
                 f"(n={ov['verify']['n']})")
    f = m["false_success_among_claims"]
    lines.append(f"- false success among claims: {f['p']:.3f} "
                 f"({f['k']}/{f['n']})")
    lines.append(f"- disagreements (false negatives): "
                 f"{m['disagreements']}")
    lines.append(f"- policy denials: {m['policy_denials']}")
    lat = m["latency_ms"]
    lines.append(f"- latency ms: min={lat['min']} "
                 f"median(upper-middle)={lat['median_upper_middle']} "
                 f"max={lat['max']} (n={lat['n']})")
    ev = m["evidence_complete"]
    lines.append(f"- evidence complete: {ev['p']:.3f} "
                 f"({ev['k']}/{ev['n']})")
    lines.append("")


if __name__ == "__main__":
    main()
