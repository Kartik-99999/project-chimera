"""Arena analysis: recompute pilot metrics from run files only.

Compares independent contract verification against accepted
agent self-reports under matched conditions and oracle ground
truth. Every denominator is explicit; abstentions are reported
apart from errors, never folded in; uncertainty uses Wilson
score intervals plus an exact McNemar test on the paired
verifier-vs-self-report outcomes (paired by episode, with the
pooled-scenarios caveat stated wherever the number appears).
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, List, Mapping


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
