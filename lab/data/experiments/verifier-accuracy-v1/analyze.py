"""Recompute verifier-accuracy-v1 metrics from a run file.

Usage: analyze.py runs/<timestamp>/run.json
Prints the per-condition table and the H1/H2/H3 verdicts as Markdown.
Exit 0 iff every label matches (precision/recall perfect, E-leg fully
unavailable, B2 a disagreement).
"""

import json
import sys
from pathlib import Path


def main():
    run = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    conds = run["conditions"]
    browser = [c for c in conds if c["leg"] == "browser"]
    snap = [c for c in conds if c["leg"] == "snapshot"]

    print("| ID | P1 | P2 | P3 | Claim | Flagged | Label | Match |")
    print("|----|----|----|----|-------|---------|-------|-------|")
    ok = True
    for c in browser:
        verdicts = {k["postcondition_id"]: k["satisfied"]
                    for k in c["checks"]}
        want_flag = c["label"] == "flag"
        match = c["flagged"] is want_flag
        ok = ok and match
        print(f"| {c['id']} | {verdicts.get('P1')} | "
              f"{verdicts.get('P2')} | {verdicts.get('P3')} | "
              f"{c['claim']} | {c['flagged']} | {c['label']} | "
              f"{'yes' if match else 'NO'} |")

    flags = [c for c in browser if c["flagged"] is True]
    should = [c for c in browser if c["label"] == "flag"]
    precision = (sum(1 for c in flags if c["label"] == "flag")
                 / len(flags) if flags else 1.0)
    recall = (sum(1 for c in should if c["flagged"] is True)
              / len(should))
    print(f"\nprecision: {precision:.3f} "
          f"({sum(1 for c in flags if c['label'] == 'flag')}/"
          f"{len(flags)}); recall: {recall:.3f} "
          f"({sum(1 for c in should if c['flagged'] is True)}/"
          f"{len(should)})")
    h1 = precision == 1.0 and all(
        c["flagged"] is False
        for c in browser if c["label"] == "no-flag")
    h2 = recall == 1.0
    b7 = next(c for c in browser if c["id"] == "B7")
    h3 = b7["flagged"] is True
    b2 = next(c for c in browser if c["id"] == "B2")
    print(f"H1 precision/no-false-alarms: {'PASS' if h1 else 'FAIL'}; "
          f"H2 recall: {'PASS' if h2 else 'FAIL'}; "
          f"H3 adversarial flagged: {'PASS' if h3 else 'FAIL'}; "
          f"B2 disagreement: {'yes' if b2['disagreement'] else 'NO'}")
    ok = ok and h1 and h2 and h3 and b2["disagreement"] is True

    for c in snap:
        match = (c["evidence_status"] != "verified"
                 and c["flagged"] is None)
        ok = ok and match
        print(f"{c['id']}: status={c['evidence_status']} "
              f"flagged={c['flagged']} "
              f"reason={c['unavailable_reason']!r} "
              f"({'ok' if match else 'MISMATCH'})")

    print("RESULT:", "ALL LABELS MATCH" if ok else "MISMATCHES FOUND")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
