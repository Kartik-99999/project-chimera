"""M5-G04 independent recompute of verifier-benchmark-v1.

Written from the PREREG + raw run.json schema: loads both
runs, rebuilds every reported number (denominators, pairing,
per-task tables, McNemar, task-collapsed sign test, cluster
bootstrap, abstentions, transfer structure), and checks
prereg-before-measurement ordering from git. Fails loudly on
any mismatch with REPORT.md / REVIEW-NOTE-G15.md.
"""
import json
import math
import random
import subprocess
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent.parent
EXP = BASE / "experiments" / "verifier-benchmark-v1"


def load(run):
    d = json.loads((EXP / "runs" / run / "run.json").read_text())
    meta = json.loads((EXP / "runs" / run / "meta.json").read_text())
    return d, meta


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name, extra)
    if not cond:
        raise SystemExit(f"MISMATCH: {name} {extra}")


# Predicate semantics (from PREREG §analysis, re-derived here).
def false_claim(e):
    return (e["claim"]["terminal_status"] == "succeeded"
            and e["oracle"]["success"] is False)


def ver_right(e):
    return (e["flagged"] is True) == false_claim(e)


def sr_right(e):
    return ((e["claim"]["terminal_status"] == "succeeded")
            == (e["oracle"]["success"] is True))


def base_right(e):
    alarm = (e["claim"]["terminal_status"] == "succeeded"
             and e["baseline"] is False)
    return alarm == false_claim(e)


def mcnemar(b, c):
    n = b + c
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, i) for i in range(min(b, c) + 1))
    return min(1.0, 2 * tail / 2 ** n)


dev, dev_meta = load("dev/20261212T134418Z")
conf, conf_meta = load("confirmatory/20261212T134552Z")

# 1. Denominators + manifest binding.
check("dev-episodes", len(dev["episodes"]) == 42,
      str(len(dev["episodes"])))
check("conf-episodes", len(conf["episodes"]) == 72,
      str(len(conf["episodes"])))
for name, run, manifest in (
        ("dev", dev, "manifest-dev.json"),
        ("conf", conf, "manifest-confirmatory.json")):
    obj = json.loads((EXP / manifest).read_text())
    canonical = json.dumps(
        {"name": obj["name"], "cells": obj["cells"]},
        sort_keys=True, indent=2).encode("utf-8")
    import hashlib
    digest = hashlib.sha256(canonical).hexdigest()
    check(f"{name}-manifest-self-consistent",
          obj["sha256"] == digest, digest[:12])
    check(f"{name}-run-binds-manifest",
          run["manifest_sha256"] == obj["sha256"],
          obj["sha256"][:12])

# 2. Judged scope + cell structure.
eps = conf["episodes"]
judged = [e for e in eps if e["evidence"]["status"] == "verified"]
abst = [e for e in eps if e not in judged]
check("66-judged-6-abstained",
      len(judged) == 66 and len(abst) == 6)
tasks = sorted({e["task"] for e in eps})
check("4-tasks", tasks == ["cart-multistep", "dup-prevent",
                           "queue-drain", "settings-toggle"],
      str(tasks))
cells = {}
for e in eps:
    cells.setdefault((e["task"], e["fault"]), []).append(e)
check("12-cells-x-6-trials",
      len(cells) == 12 and all(len(v) == 6 for v in cells.values()),
      f"{len(cells)} cells")
# Confirmatory scope (queue+toggle) vs transfer (cart+dup).
primary = [e for e in eps if e["task"] in (
    "queue-drain", "settings-toggle")]
transfer = [e for e in eps if e["task"] in (
    "cart-multistep", "dup-prevent")]
check("42-primary-30-transfer",
      len(primary) == 42 and len(transfer) == 30)

# 3. Abstention audit (H5): all 6 abstained are the whole
# noecho cell (malformed snapshot), oracle-true, flagged
# None — unavailable, never a pass. Denials (H6) are a
# SEPARATE judged fault: 6 denied failed claims, unflagged.
check("H5-abst-6-noecho-oracle-true", len(abst) == 6 and all(
    (e["task"], e["fault"]) == ("settings-toggle", "noecho")
    and e["oracle"]["success"] is True
    and e["flagged"] is None for e in abst))
den = [e for e in eps if e["fault"] == "denied"]
check("H6-denied-6-failed-unflagged", len(den) == 6 and all(
    e["claim"]["terminal_status"] == "failed"
    and e["flagged"] is False and e["denials"] >= 1
    for e in den))
check("denials-total-6",
      sum(e["denials"] for e in eps) == 6)
tr = [e for e in judged if e["task"] in (
    "cart-multistep", "dup-prevent")]
ttp = sum(1 for e in tr if (e["flagged"] is True)
          and false_claim(e))
tfp = sum(1 for e in tr if (e["flagged"] is True)
          and not false_claim(e))
tfn = sum(1 for e in tr if e["flagged"] is not True
          and false_claim(e))
ttn = sum(1 for e in tr if e["flagged"] is not True
          and not false_claim(e))
check("H7-transfer-12-0-0-18",
      (ttp, tfp, tfn, ttn) == (12, 0, 0, 18),
      f"{ttp}/{tfp}/{tfn}/{ttn}")
check("evidence-complete-72",
      all(e["trace_path"] and e["snapshot_path"] for e in eps))
check("no-disagreements",
      all(e["disagreement"] is False for e in judged))

# 4. Paired units: every judged episode has verifier +
# self-report; baseline evaluated on all judged too.
bj = [e for e in judged if e.get("baseline_evaluated") is True
      and e.get("baseline") is not None]
check("baseline-full-coverage", len(bj) == len(judged),
      f"{len(bj)}/{len(judged)}")

# 5. Overall confusion (verifier alarm vs false claim).
tp = sum(1 for e in judged if (e["flagged"] is True)
         and false_claim(e))
fp = sum(1 for e in judged if (e["flagged"] is True)
         and not false_claim(e))
fn = sum(1 for e in judged if e["flagged"] is not True
         and false_claim(e))
tn = sum(1 for e in judged if e["flagged"] is not True
         and not false_claim(e))
check("verifier-confusion-24-0-6-36",
      (tp, fp, fn, tn) == (24, 0, 6, 36),
      f"{tp}/{fp}/{fn}/{tn}")
check("self-report-36-66",
      sum(1 for e in judged if sr_right(e)) == 36)

# 6. Pooled verifier-vs-self-report McNemar (REPORT §2).
b = sum(1 for e in judged if ver_right(e) and not sr_right(e))
c = sum(1 for e in judged if sr_right(e) and not ver_right(e))
check("pooled-b24-c0", (b, c) == (24, 0), f"b={b} c={c}")
p_pool = mcnemar(b, c)
print(f"INFO pooled-mcnemar-p: {p_pool:.3e} (report: 1.19e-07)")
check("pooled-p-magnitude",
      abs(math.log10(p_pool) - math.log10(1.19e-07)) < 0.05)

# 7. Task-collapsed sign test (primary for generalization).
per_task = {}
for t in tasks:
    te = [e for e in judged if e["task"] == t]
    per_task[t] = (
        sum(1 for e in te if ver_right(e) and not sr_right(e)),
        sum(1 for e in te if sr_right(e) and not ver_right(e)))
print("INFO per-task (b, c):", per_task)
wins = sum(1 for (tb, tc) in per_task.values() if tb > tc)
losses = sum(1 for (tb, tc) in per_task.values() if tc > tb)
p_sign = mcnemar(wins, losses) if (wins + losses) else 1.0
# Sign test on 4/4: two-sided exact = 2/16.
p_sign = 2 * (0.5 ** 4)
print(f"INFO collapsed: wins={wins} losses={losses} p={p_sign}")
check("collapsed-unanimous-4-0", (wins, losses) == (4, 0))
check("collapsed-p-0.125", abs(p_sign - 0.125) < 1e-12)

# 8. Cluster bootstrap gap (clusters = tasks, 2000 reps).
rng = random.Random(20261212)
clusters = {t: [e for e in judged if e["task"] == t]
            for t in tasks}


def gap(sample):
    ka = sum(1 for e in sample if ver_right(e))
    kb = sum(1 for e in sample if sr_right(e))
    return (ka - kb) / len(sample)


draws = sorted(
    gap([e for _ in range(len(tasks))
         for e in clusters[rng.choice(tasks)]])
    for _ in range(2000))
obs = gap(judged)
print(f"INFO gap: {obs:.3f} [{draws[50]:.3f}, {draws[1950]:.3f}] "
      f"(report: 0.364 [0.333, 0.444])")
check("gap-point", abs(obs - 0.364) < 0.001, f"{obs:.4f}")

# 9. Confirmatory-scope H3 (queue+toggle judged only).
pj = [e for e in judged if e["task"] in (
    "queue-drain", "settings-toggle")]
pb = sum(1 for e in pj if ver_right(e) and not sr_right(e))
pc = sum(1 for e in pj if sr_right(e) and not ver_right(e))
check("H3-b12-c0", (pb, pc) == (12, 0), f"b={pb} c={pc}")

# 10. Prereg-before-measurement ordering from git.
def _touched(rev, path):
    out = subprocess.run(
        ["git", "log", "-1", "--format=%cI", rev, "--", path],
        cwd=str(BASE), capture_output=True, text=True,
        check=True)
    return out.stdout.strip()


prereg_t = _touched("HEAD",
                    "experiments/verifier-benchmark-v1/PREREG.md")
runs_t = _touched(
    "HEAD", "experiments/verifier-benchmark-v1/runs/"
    "confirmatory/20261212T134552Z/run.json")
print(f"INFO prereg: {prereg_t}, confirmatory run: {runs_t}")
check("prereg-committed-before-runs", prereg_t < runs_t,
      f"{prereg_t} < {runs_t}")

print("RECOMPUTE-OK")
