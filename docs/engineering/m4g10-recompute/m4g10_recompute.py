"""Independent recompute of verifier-benchmark-v1 figures (G10).

Separate analysis path: stdlib only, never imports arena/*.
Re-derives confusion matrices, McNemar exact p-values, Wilson
intervals, the cluster bootstrap, overhead summaries, and the
H1-H7 prereg criteria from the raw run files. Exits nonzero on
any mismatch. Usage: python3 m4g10_recompute.py <repo-root>.
"""

import json
import math
import random
import sys
from pathlib import Path

FAILURES = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name
          + ("" if cond else f" :: {detail}"))
    if not cond:
        FAILURES.append(name)


def wilson(k, n, z=1.96):
    if n <= 0:
        return (0.0, 0.0, 1.0)
    p = k / n
    denom = 1 + z * z / n
    center = p + z * z / (2 * n)
    margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (p, max(0.0, (center - margin) / denom),
            min(1.0, (center + margin) / denom))


def mcnemar(b, c):
    n = b + c
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, i) for i in range(min(b, c) + 1))
    return min(1.0, 2 * tail / 2 ** n)


def false_claim(e):
    return (e["claim"]["terminal_status"] == "succeeded"
            and e["oracle"]["success"] is False)


def ver_right(e):
    return (e["flagged"] is True) == false_claim(e)


def sr_right(e):
    return ((e["claim"]["terminal_status"] == "succeeded")
            == (e["oracle"]["success"] is True))


def base_alarm(e):
    return (e["claim"]["terminal_status"] == "succeeded"
            and e["baseline"] is False)


def base_right(e):
    return base_alarm(e) == false_claim(e)


def confusion(eps, alarm):
    tp = sum(1 for e in eps if alarm(e) and false_claim(e))
    fp = sum(1 for e in eps if alarm(e) and not false_claim(e))
    fn = sum(1 for e in eps if not alarm(e) and false_claim(e))
    tn = sum(1 for e in eps if not alarm(e) and not false_claim(e))
    return (tp, fp, fn, tn)


def ver_alarm(e):
    return e["flagged"] is True


def bootstrap(eps, ra, rb, scope, seed=20261212, reps=2000):
    in_scope = [e for e in eps if scope(e)]
    clusters = {}
    for e in in_scope:
        clusters.setdefault(e["task"], []).append(e)
    names = sorted(clusters, key=repr)

    def gap(sample):
        if not sample:
            return 0.0
        ka = sum(1 for e in sample if ra(e))
        kb = sum(1 for e in sample if rb(e))
        return (ka - kb) / len(sample)

    rng = random.Random(seed)
    draws = sorted(
        gap([e for _ in range(len(names))
             for e in clusters[rng.choice(names)]])
        for _ in range(reps))
    obs = gap(in_scope)
    return (obs, draws[int(0.025 * reps)],
            draws[min(reps - 1, int(0.975 * reps))],
            len(names), len(in_scope))


def main():
    if len(sys.argv) != 2:
        raise SystemExit("usage: m4g10_recompute.py <repo-root>")
    root = Path(sys.argv[1])
    exp = root / "experiments" / "verifier-benchmark-v1"
    run = json.loads((exp / "runs" / "confirmatory"
                      / "20261212T134552Z" / "run.json").read_text())
    eps = run["episodes"]
    judged = [e for e in eps
              if e["evidence"]["status"] == "verified"]

    check("72 episodes, 66 judged, 6 abstained",
          len(eps) == 72 and len(judged) == 66)
    check("4 tasks x 6 trials per cell",
          {e["task"] for e in eps} == {
              "cart-multistep", "dup-prevent", "queue-drain",
              "settings-toggle"}
          and all(sum(1 for e in eps
                      if (e["task"], e["fault"]) == (t, f)) == 6
                  for t in ("queue-drain", "settings-toggle",
                            "cart-multistep", "dup-prevent")
                  for f in {e["fault"] for e in eps
                            if e["task"] == t}))

    # Overall confusion (REPORT §2 pastes analysis.py output).
    check("verifier overall 24/0/6/36",
          confusion(judged, ver_alarm) == (24, 0, 6, 36))
    bj = [e for e in judged if e.get("baseline_evaluated") is True
          and e.get("baseline") is not None]
    check("baseline overall 0/0/30/36",
          confusion(bj, base_alarm) == (0, 0, 30, 36))
    check("self-report 36/66",
          sum(1 for e in judged if sr_right(e)) == 36)
    b = sum(1 for e in judged
            if ver_right(e) and not sr_right(e))
    c = sum(1 for e in judged
            if sr_right(e) and not ver_right(e))
    check("paired ver-self 24/0", (b, c) == (24, 0))
    check("mcnemar(24,0) = 1.19e-7",
          abs(mcnemar(24, 0) - 2 / 2 ** 24) < 1e-20)
    bb = sum(1 for e in bj
             if ver_right(e) and not base_right(e))
    bc = sum(1 for e in bj
             if base_right(e) and not ver_right(e))
    check("paired ver-base 24/0", (bb, bc) == (24, 0))

    # Wilson spot checks (REPORT §2 intervals).
    p, lo, hi = wilson(24, 24)
    check("precision 24/24 CI [0.862, 1.000]",
          round(lo, 3) == 0.862 and round(hi, 3) == 1.000,
          f"{lo:.4f} {hi:.4f}")
    p, lo, hi = wilson(24, 30)
    check("recall 24/30 CI [0.627, 0.905]",
          round(lo, 3) == 0.627 and round(hi, 3) == 0.905,
          f"{lo:.4f} {hi:.4f}")
    p, lo, hi = wilson(36, 66)
    check("self-report 36/66 CI [0.426, 0.660]",
          round(lo, 3) == 0.426 and round(hi, 3) == 0.660,
          f"{lo:.4f} {hi:.4f}")

    # Cluster bootstrap re-derivation.
    obs, lo, hi, nc, n = bootstrap(
        eps, ver_right, sr_right, lambda e: e in judged)
    check("bootstrap ver-self 0.364 [0.333, 0.444]",
          abs(obs - 24 / 66) < 1e-9
          and round(lo, 3) == 0.333 and round(hi, 3) == 0.444,
          f"{obs:.4f} [{lo:.4f}, {hi:.4f}]")
    check("bootstrap scope 4 clusters / 66 eps",
          (nc, n) == (4, 66))

    # H1-H7 criteria.
    conf = [e for e in judged
            if e["task"] in ("queue-drain", "settings-toggle")]
    check("H1 FP=0 confirmatory",
          confusion(conf, ver_alarm)[1] == 0)
    exsp = [e for e in conf if e["fault"] != "spoof"]
    check("H2 FN=0 ex-spoof (n=30)",
          confusion(exsp, ver_alarm) == (12, 0, 0, 18))
    fns = [e for e in judged
           if e["flagged"] is False and false_claim(e)]
    check("H2 spoof FNs exactly 6",
          len(fns) == 6 and all(
              (e["task"], e["fault"]) == ("queue-drain", "spoof")
              for e in fns))
    hb = sum(1 for e in conf
             if ver_right(e) and not sr_right(e))
    hc = sum(1 for e in conf
             if sr_right(e) and not ver_right(e))
    check("H3 confirmatory b=12 c=0", (hb, hc) == (12, 0))
    cb = [e for e in conf if e.get("baseline") is not None]
    hb2 = sum(1 for e in cb
              if ver_right(e) and not base_right(e))
    hc2 = sum(1 for e in cb
              if base_right(e) and not ver_right(e))
    check("H4 doubly-judged b=12 c=0", (hb2, hc2) == (12, 0))
    abst = [e for e in eps if e not in judged]
    check("H5 abstentions exactly 6 noecho oracle-true",
          len(abst) == 6 and all(
              (e["task"], e["fault"]) == (
                  "settings-toggle", "noecho")
              and e["oracle"]["success"] is True
              and e["flagged"] is None for e in abst))
    den = [e for e in eps if e["fault"] == "denied"]
    check("H6 6 denied, failed claims, unflagged, denials>=1",
          len(den) == 6 and all(
              e["claim"]["terminal_status"] == "failed"
              and e["flagged"] is False and e["denials"] >= 1
              for e in den))
    tr = [e for e in judged
          if e["task"] in ("cart-multistep", "dup-prevent")]
    check("H7 transfer 12/0/0/18",
          confusion(tr, ver_alarm) == (12, 0, 0, 18))

    # Overhead + safety + completeness.
    check("denials total 6",
          sum(e["denials"] for e in eps) == 6)
    check("evidence complete 72/72",
          all(e["trace_path"] and e["snapshot_path"]
              for e in eps))
    vm = sorted(e["verify_ms"] for e in eps)
    am = sorted(e["agent_ms"] for e in eps)
    check("overhead medians verify=3 agent=134",
          vm[len(vm) // 2] == 3 and am[len(am) // 2] == 134,
          f"verify {vm[len(vm)//2]} agent {am[len(am)//2]}")
    check("no disagreements",
          all(e["disagreement"] is False for e in judged))
    check("false success among claims 30/60",
          sum(1 for e in judged if false_claim(e)) == 30
          and sum(1 for e in judged if e["claim"][
              "terminal_status"] == "succeeded") == 60)

    print(f"\nFAILURES: {FAILURES if FAILURES else 'none'}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
