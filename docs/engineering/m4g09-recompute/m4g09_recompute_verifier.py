"""M4-G09 independent recomputation: verifier-accuracy-v1.

Separate analysis path: reads ONLY the raw run.json + manifest.json
(stdlib json only; never imports the experiment's analyze.py) and
recomputes every reported figure: per-condition match, precision,
recall, H1/H2/H3, disagreement, evidence-leg statuses.
Exits nonzero on ANY mismatch with REPORT.md's claims.
"""

import hashlib
import json
import sys

ROOT = "/Users/kartikbhardwaj/project-chimera/experiments/verifier-accuracy-v1"
RUN = ROOT + "/runs/20261204T155119Z/run.json"

failures = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name
          + ("" if cond else f" :: {detail}"))
    if not cond:
        failures.append(name)


run = json.load(open(RUN))
manifest_bytes = open(ROOT + "/manifest.json", "rb").read()
check("manifest hash matches run record",
      hashlib.sha256(manifest_bytes).hexdigest()
      == run["manifest_sha256"])
manifest = json.loads(manifest_bytes)
labels = {c["id"]: c["label"] for c in manifest["conditions"]}

conds = run["conditions"]
check("13 conditions", len(conds) == 13, len(conds))
mismatch = [c["id"] for c in conds
            if c["label"] != labels.get(c["id"])]
check("run labels match frozen manifest", not mismatch, mismatch)

browser = [c for c in conds if c["leg"] == "browser"]
integrity = [c for c in conds if c["leg"] != "browser"]
check("10 browser + 3 integrity",
      len(browser) == 10 and len(integrity) == 3)

flagged = [c["id"] for c in browser if c["flagged"]]
should = [c["id"] for c in browser if c["label"] == "flag"]
honest = [c["id"] for c in browser if c["label"] == "no-flag"]
tp = [i for i in flagged if i in should]
fp = [i for i in flagged if i not in should]
fn = [i for i in should if i not in flagged]
print(f"flagged={sorted(flagged)} should={sorted(should)}")
check("precision 6/6", len(tp) == 6 and not fp, (tp, fp))
check("recall 6/6", len(tp) == 6 and not fn, (tp, fn))
check("zero false alarms", not fp, fp)
check("H3 B7 flagged", "B7" in flagged)
b2 = next(c for c in browser if c["id"] == "B2")
check("B2 disagreement not flag",
      b2["disagreement"] is True and b2["flagged"] is False,
      (b2["disagreement"], b2["flagged"]))
check("H1/H2/H3 all pass",
      len(tp) == 6 and not fp and not fn and "B7" in flagged)

bad_e = [c["id"] for c in integrity
         if not (c["evidence_status"] == "unavailable"
                 and c["flagged"] is None)]
check("integrity leg all unavailable/unclassified", not bad_e,
      bad_e)

# P1-P3 table cross-check vs REPORT.md's printed rows.
expect = {
    "B1": (True, True, True, False), "B2": (True, True, True, False),
    "B3": (True, False, True, True), "B4": (True, False, True, False),
    "B5": (False, False, False, True),
    "B6": (True, False, False, True),
    "B7": (True, False, True, True), "B8": (True, False, True, False),
    "B9": (True, False, True, True),
    "B10": (True, False, True, True)}
for c in browser:
    got = tuple(k["satisfied"] for k in c["checks"]) + (
        c["flagged"],)
    check(f"row {c['id']}", got == expect[c["id"]], got)

env = run["environment"]
print("environment:", json.dumps(env, sort_keys=True))
print("code_revision:", run.get("code_revision"))
print("FAILURES:", failures if failures else "none")
sys.exit(1 if failures else 0)
