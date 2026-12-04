"""Compare a repro run against the frozen pilot results.

Usage: compare.py runs/<timestamp>
Exit 0 iff all 10 measured episodes match on
(agent_terminal_status, verification status, all_satisfied).
"""

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
FROZEN = ROOT / "experiments" / "matched-budget-v1" / "runs"

ARMS = (("repro-pilot-chimera", "pilot-mb-v1-chimera"),
        ("repro-pilot-replay-100", "pilot-mb-v1-replay-100"),
        ("repro-pilot-replay-1000", "pilot-mb-v1-replay-1000"),
        ("repro-pilot-replay-2500", "pilot-mb-v1-replay-2500"),
        ("repro-pilot-replay-5000", "pilot-mb-v1-replay-5000"))


def _measured(path):
    run = json.loads(Path(path).read_text(encoding="utf-8"))
    eps = [e for e in run["episodes"]
           if not e["trial_id"].startswith("warmup:")]
    return [(e["trial_id"], e["agent_terminal_status"],
             e["verification"]["status"],
             e["verification"]["all_satisfied"]) for e in eps]


def main():
    out_dir = Path(sys.argv[1])
    ok = True
    total = matched = 0
    print("| Arm | Trial | Frozen | Reproduced | Match |")
    print("|-----|-------|--------|------------|-------|")
    for repro_arm, frozen_arm in ARMS:
        frozen = _measured(FROZEN / f"{frozen_arm}.json")
        repro = _measured(out_dir / f"{repro_arm}.json")
        assert len(frozen) == len(repro) == 2, (repro_arm, frozen,
                                                repro)
        for old, new in zip(frozen, repro):
            total += 1
            match = old[1:] == new[1:]
            matched += match
            ok = ok and match
            print(f"| {repro_arm} | {old[0]} | {old[1:]} | {new[1:]} "
                  f"| {'yes' if match else 'NO'} |")
    print(f"matched {matched}/{total}")
    print("RESULT:", "REPRODUCED" if ok else "DIVERGED")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
