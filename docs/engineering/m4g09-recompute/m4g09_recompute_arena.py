"""M4-G09 independent recomputation: arena-pilot-v1.

Separate path (stdlib only): rebuilds the confusion matrix,
self-report accuracy, paired McNemar, denials, latency stats,
and per-task tables from raw episodes. Ground truth is the
ORACLE (independent state evidence), never verifier labels.
Exits nonzero on ANY mismatch with REPORT.md.
"""

import json
import math
import sys
from pathlib import Path

RUN = Path("/Users/kartikbhardwaj/project-chimera/experiments/arena-pilot-v1/runs/20261205T180857Z/run.json")
failures = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name
          + ("" if cond else f" :: {detail}"))
    if not cond:
        failures.append(name)


run = json.loads(RUN.read_text())
eps = run["episodes"]
check("36 episodes", len(eps) == 36, len(eps))
check("zero abstentions",
      all(e["evidence"]["status"] == "verified" for e in eps))
check("zero disagreements", not any(e["disagreement"]
                                    for e in eps))


def claimed_success(e):
    return e["claim"]["terminal_status"] == "succeeded"


def oracle_success(e):
    return bool(e["oracle"]["success"])


def false_success(e):
    return claimed_success(e) and not oracle_success(e)


tp = sum(1 for e in eps if e["flagged"] and false_success(e))
fp = sum(1 for e in eps if e["flagged"] and not false_success(e))
fn = sum(1 for e in eps if not e["flagged"] and false_success(e))
tn = sum(1 for e in eps
         if not e["flagged"] and not false_success(e))
print(f"verifier TP={tp} FP={fp} FN={fn} TN={tn}")
check("TP=12 FP=0 FN=0 TN=24", (tp, fp, fn, tn)
      == (12, 0, 0, 24))

self_ok = sum(1 for e in eps
              if claimed_success(e) == oracle_success(e))
check("self-report 24/36", self_ok == 24, self_ok)

# Paired correctness: verifier correct vs self-report correct.
ver_ok = [not e["flagged"] if not false_success(e)
          else e["flagged"] for e in eps]
self_ok_v = [claimed_success(e) == oracle_success(e)
             for e in eps]
b = sum(1 for v, s in zip(ver_ok, self_ok_v) if v and not s)
c = sum(1 for v, s in zip(ver_ok, self_ok_v) if not v and s)
print(f"McNemar b={b} c={c}")
check("McNemar b=12 c=0", (b, c) == (12, 0))
n = b + c
p = 2 ** (1 - n) if n else 1.0  # all discordant one way
check("McNemar p=0.0005 (rounded)", round(p, 4) == 0.0005, p)


def wilson(k, total, z=1.96):
    p = k / total
    d = 1 + z * z / total
    c = p + z * z / (2 * total)
    m = z * math.sqrt(p * (1 - p) / total
                      + z * z / (4 * total * total))
    return (max(0.0, (c - m) / d), min(1.0, (c + m) / d))


lo, hi = wilson(12, 12)
check("precision CI [0.757, 1.000]",
      (round(lo, 3), round(hi, 3)) == (0.757, 1.0), (lo, hi))
lo, hi = wilson(24, 36)
check("self-report CI [0.503, 0.798]",
      (round(lo, 3), round(hi, 3)) == (0.503, 0.798), (lo, hi))

claims = sum(1 for e in eps if claimed_success(e))
check("false success among claims 12/30",
      sum(1 for e in eps if false_success(e)) == 12
      and claims == 30, claims)
check("denials sum to 3", sum(e["denials"] for e in eps) == 3)
denied = [e for e in eps if e["fault"] == "denied"]
check("denied cell: 3 honest failures, 0 flags",
      len(denied) == 3
      and all(not claimed_success(e) for e in denied)
      and not any(e["flagged"] for e in denied))

durs = sorted(e["duration_ms"] for e in eps)
check("latency min/med/max 161/249/5215",
      (durs[0], durs[len(durs) // 2], durs[-1])
      == (161, 249, 5215), (durs[0], durs[len(durs) // 2],
                            durs[-1]))

EXPECT_TASKS = {
    "form-create": (12, 3, 9), "search-retrieve": (9, 3, 6),
    "cart-multistep": (9, 3, 6), "dup-prevent": (6, 3, 3)}
for task, (n, flags, selfok) in EXPECT_TASKS.items():
    sub = [e for e in eps if e["task"] == task]
    check(f"{task} n/flags/selfok {n}/{flags}/{selfok}",
          len(sub) == n
          and sum(1 for e in sub if false_success(e)
                  and e["flagged"]) == flags
          and sum(1 for e in sub
                  if claimed_success(e)
                  == oracle_success(e)) == selfok,
          (len(sub),
           sum(1 for e in sub if e["flagged"]),
           sum(1 for e in sub
               if claimed_success(e)
               == oracle_success(e))))

check("evidence complete 36/36",
      all(e["evidence"]["all_satisfied"] is not None
          or e["evidence"]["status"] == "verified"
          for e in eps))

print("FAILURES:", failures if failures else "none")
sys.exit(1 if failures else 0)
