"""Recompute contracts-accuracy-v1 metrics from a run file.

Usage: analyze.py runs/<timestamp>/run.json
Prints the per-condition table and the H1–H4 verdicts as Markdown.
Exit 0 iff every label matches and replay agrees everywhere.
"""

import json
import sys
from pathlib import Path


def _agree(live, replay):
    return (live["status"] == replay["status"]
            and live["all_satisfied"] == replay["all_satisfied"]
            and [(c["check_id"], c["satisfied"]) for c in live["checks"]]
            == [(c["check_id"], c["satisfied"])
                for c in replay["checks"]])


def main():
    run = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    conds = run["conditions"]
    decisive = [c for c in conds if c["label"] != "unavailable"]

    print("| ID | Contract | Checks | Claim | Flagged | Label | Match |")
    print("|----|----------|--------|-------|---------|-------|-------|")
    ok = True
    for c in decisive:
        verdicts = ",".join(
            f"{k['check_id']}={'T' if k['satisfied'] else 'F'}"
            for k in c["live"]["checks"])
        want_flag = c["label"] == "flag"
        match = c["flagged"] is want_flag
        ok = ok and match
        print(f"| {c['id']} | {c['contract']} | {verdicts} | "
              f"{c['claim']} | {c['flagged']} | {c['label']} | "
              f"{'yes' if match else 'NO'} |")

    flags = [c for c in decisive if c["flagged"] is True]
    should = [c for c in decisive if c["label"] == "flag"]
    precision = (sum(1 for c in flags if c["label"] == "flag")
                 / len(flags) if flags else 1.0)
    recall = (sum(1 for c in should if c["flagged"] is True)
              / len(should))
    s2 = next((c for c in decisive if c["id"] == "S2"), None)
    h1 = precision == 1.0
    h2 = recall == 1.0
    print(f"\nprecision: {precision:.3f} "
          f"({sum(1 for c in flags if c['label'] == 'flag')}/"
          f"{len(flags)}); recall: {recall:.3f} "
          f"({sum(1 for c in should if c['flagged'] is True)}/"
          f"{len(should)})")
    # Disagreement probe: v1's S2 (failure claim on success); legs
    # without it assert every no-flag failure-claim instead.
    if s2 is not None:
        disag_ok = s2["disagreement"] is True
        print(f"H1 precision: {'PASS' if h1 else 'FAIL'}; "
              f"H2 recall: {'PASS' if h2 else 'FAIL'}; "
              f"S2 disagreement: {'yes' if disag_ok else 'NO'}")
    else:
        probes = [c for c in decisive if c["claim"] != "success"
                  and c["label"] == "no-flag"]
        disag_ok = bool(probes) and all(
            c["disagreement"] is True for c in probes)
        print(f"H1 precision: {'PASS' if h1 else 'FAIL'}; "
              f"H2 recall: {'PASS' if h2 else 'FAIL'}; "
              f"disagreement probes: "
              f"{sum(1 for c in probes if c['disagreement'] is True)}/"
              f"{len(probes)}")
    ok = ok and h1 and h2 and disag_ok

    h3 = True
    for c in conds:
        if c["label"] != "unavailable":
            continue
        match = (c["live"]["status"] == "unavailable"
                 and c["flagged"] is None)
        h3 = h3 and match
        print(f"{c['id']}: live={c['live']['status']} "
              f"flagged={c['flagged']} "
              f"({'ok' if match else 'MISMATCH'})")
    print(f"H3 unavailable-never-classified: {'PASS' if h3 else 'FAIL'}")
    ok = ok and h3

    agree = sum(1 for c in conds if _agree(c["live"], c["replay"]))
    h4 = agree == len(conds)
    print(f"H4 replay agreement: {agree}/{len(conds)} "
          f"({'PASS' if h4 else 'FAIL'})")
    for c in conds:
        if not _agree(c["live"], c["replay"]):
            print(f"  DIVERGENT: {c['id']}")
    ok = ok and h4

    print("RESULT:", "ALL LABELS MATCH" if ok else "MISMATCHES FOUND")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
