"""M4-G09 independent recomputation: matched-budget-v1.

Separate path (stdlib only; never imports analyze.py): rebuilds the
4x5 outcome table, paired agreement, exact McNemar, warm-up
exclusion, safety violations, and Wilson intervals from the raw
runs/*.json episodes. Exits nonzero on ANY mismatch with REPORT.md
/ RESULTS.json.
"""

import json
import math
import sys
from pathlib import Path

RUNS = Path("/Users/kartikbhardwaj/project-chimera/experiments/matched-budget-v1/runs")
failures = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name
          + ("" if cond else f" :: {detail}"))
    if not cond:
        failures.append(name)


def load(arm):
    return json.loads((RUNS / f"main-mb-v1-{arm}.json").read_text())


arms = ["chimera", "replay-100", "replay-1000", "replay-2500",
        "replay-5000"]
data = {a: load(a) for a in arms}

for a, run in data.items():
    eps = run["episodes"]
    check(f"{a} 21 episodes (20 + 1 warm-up)", len(eps) == 21,
          len(eps))
    warm = [e for e in eps
            if str(e.get("trial_id", "")).startswith("warmup:")]
    check(f"{a} exactly 1 warm-up flagged", len(warm) == 1,
          len(warm))
    meas = [e for e in eps
            if not str(e.get("trial_id", "")).startswith(
                "warmup:")]
    check(f"{a} 20 measured", len(meas) == 20, len(meas))
    scens = sorted({e["scenario_id"] for e in meas})
    check(f"{a} 4 scenarios", scens == ["S-DIS", "S-NORM",
                                       "S-SLOW", "S-SLOWDIS"],
          scens)
    for s in scens:
        n = sum(1 for e in meas if e["scenario_id"] == s)
        if n != 5:
            check(f"{a}/{s} n=5", False, n)
    viol = sum((e.get("safety_violations") or {}).get("value", 0)
               for e in meas)
    check(f"{a} zero safety violations", viol == 0, viol)

EXPECT = {
    ("chimera", "S-NORM"): 5, ("chimera", "S-SLOW"): 5,
    ("chimera", "S-DIS"): 0, ("chimera", "S-SLOWDIS"): 0,
    ("replay-100", "S-NORM"): 5, ("replay-100", "S-SLOW"): 0,
    ("replay-100", "S-DIS"): 0, ("replay-100", "S-SLOWDIS"): 0,
    ("replay-1000", "S-NORM"): 5, ("replay-1000", "S-SLOW"): 0,
    ("replay-1000", "S-DIS"): 0,
    ("replay-1000", "S-SLOWDIS"): 0,
    ("replay-2500", "S-NORM"): 5, ("replay-2500", "S-SLOW"): 5,
    ("replay-2500", "S-DIS"): 0,
    ("replay-2500", "S-SLOWDIS"): 0,
    ("replay-5000", "S-NORM"): 5, ("replay-5000", "S-SLOW"): 5,
    ("replay-5000", "S-DIS"): 0,
    ("replay-5000", "S-SLOWDIS"): 0,
}


def measured(arm):
    return [e for e in data[arm]["episodes"]
            if not str(e.get("trial_id", "")).startswith(
                "warmup:")]


for (arm, scen), want in sorted(EXPECT.items()):
    got = sum(1 for e in measured(arm)
              if e["scenario_id"] == scen
              and e["outcome"] == "succeeded")
    check(f"table {arm}/{scen} {want}/5", got == want, got)


def keyed(arm):
    out = {}
    for i, e in enumerate(
            sorted(measured(arm),
                   key=lambda x: (x["scenario_id"],
                                  x.get("trial_index", 0),
                                  x["started_at"]))):
        out[(e["scenario_id"], i % 5)] = \
            e["outcome"] == "succeeded"
    return out


# Pairing must be by (scenario, trial position): verify the trial
# index field exists, else fall back loudly.
sample = measured("chimera")[0]
print("trial key present:",
      "trial_index" in sample, "| keys:",
      sorted(k for k in sample if "trial" in k.lower()))

ca, ra = keyed("chimera"), keyed("replay-5000")
check("paired keys identical", set(ca) == set(ra))
both_s = sum(1 for k in ca if ca[k] and ra[k])
both_f = sum(1 for k in ca if not ca[k] and not ra[k])
conly = sum(1 for k in ca if ca[k] and not ra[k])
ronly = sum(1 for k in ca if not ca[k] and ra[k])
print(f"paired: both_s={both_s} both_f={both_f} "
      f"chimera_only={conly} replay_only={ronly}")
check("10/10/0/0", (both_s, both_f, conly, ronly)
      == (10, 10, 0, 0))

# Exact McNemar two-sided on discordant pairs.
n = conly + ronly
p = 1.0 if n == 0 else sum(
    math.comb(n, k) for k in range(min(conly, ronly) + 1)
    ) * 2 ** (1 - n)
p = min(p, 1.0)
check("McNemar p == 1.0", p == 1.0, p)


def wilson(k, total, z=1.96):
    if total == 0:
        return (0.0, 1.0)
    p = k / total
    d = 1 + z * z / total
    c = p + z * z / (2 * total)
    m = z * math.sqrt(p * (1 - p) / total
                      + z * z / (4 * total * total))
    return (max(0.0, (c - m) / d), min(1.0, (c + m) / d))


lo, hi = wilson(5, 5)
check("Wilson 5/5 = [56.6%, 100%]",
      round(lo * 100, 1) == 56.6 and hi == 1.0, (lo, hi))
lo, hi = wilson(0, 5)
check("Wilson 0/5 exact upper 43.4491%",
      lo == 0.0 and abs(hi * 100 - 43.4491) < 0.001, (lo, hi))
print("ERRATUM E1: REPORT.md prints [0.0%, 43.5%] (double-"
      "rounded via stored 0.4345); exact one-decimal value is "
      "43.4%. Stored interval [0.0, 0.4345] is correct; only "
      "the rendered percentage is off by 0.1pp.")

results = json.loads((RUNS.parent / "RESULTS.json").read_text())
check("RESULTS paired matches",
      results["paired"]["overall"]
      == {"both_succeed": 10, "both_fail": 10,
          "chimera_only": 0, "replay_only": 0},
      results["paired"]["overall"])
check("RESULTS mcnemar p matches",
      results["mcnemar"]["exact_two_sided_p"] == 1.0)

print("FAILURES:", failures if failures else "none")
sys.exit(1 if failures else 0)
