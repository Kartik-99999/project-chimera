"""Run verifier-accuracy-v1: constructed states vs verifier verdicts.

Verifies fixture hashes against manifest.json, observes every browser
condition in real Chromium through the production capture path, judges
the scripted claims with the production verifier, and writes a
self-describing run file. No model, no network, no randomness.
"""

import hashlib
import json
import platform
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT))

from benchmarks.verifier import (  # noqa: E402
    capture_page_state,
    classify_false_success,
    is_verifier_disagreement,
    verify_postconditions,
)
from playwright.sync_api import sync_playwright  # noqa: E402

CLAIM_TO_STATUS = {"success": "succeeded", "failure": "failed"}


def _sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _revision():
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, check=True,
            capture_output=True, text=True).stdout.strip()
    except Exception:  # noqa: BLE001 — recorded, not fatal
        return "unknown"


def main():
    manifest = json.loads((HERE / "manifest.json").read_text(
        encoding="utf-8"))
    for name, want in manifest["fixtures_sha256"].items():
        got = _sha256(HERE / "fixtures" / name)
        if got != want:
            raise SystemExit(
                f"fixture {name} hash mismatch: manifest frozen, "
                f"file changed (got {got[:12]}...)")
    manifest_sha = _sha256(HERE / "manifest.json")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = HERE / "runs" / stamp
    out_dir.mkdir(parents=True, exist_ok=True)

    records = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        chromium = browser.version
        for cond in manifest["conditions"]:
            records.append(_run_condition(browser, cond))
        browser.close()

    try:
        from importlib import metadata as _metadata

        playwright_version = _metadata.version("playwright")
    except Exception:  # noqa: BLE001 — recorded, not fatal
        playwright_version = "unknown"

    run = {
        "experiment": manifest["experiment"],
        "manifest_sha256": manifest_sha,
        "code_revision": _revision(),
        "started_at": stamp,
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "playwright": playwright_version,
            "chromium": chromium,
        },
        "conditions": records,
    }
    (out_dir / "run.json").write_text(json.dumps(run, indent=2),
                                      encoding="utf-8")
    print(f"wrote {out_dir / 'run.json'} ({len(records)} conditions)")


def _run_condition(browser, cond):
    run_id = "cond-" + cond["id"]
    observation = None
    if cond["leg"] == "browser":
        page = browser.new_page()
        try:
            page.goto((HERE / cond["fixture"]).as_uri())
            observation = capture_page_state(page)
        finally:
            page.close()
        snapshot = {**observation, "run_id": run_id}
        evaluate_as = run_id
        expected = cond["expected"]
    else:
        snapshot = cond["snapshot"]
        if isinstance(snapshot, dict):
            snapshot = dict(snapshot)
        evaluate_as = cond.get("evaluate_as_run_id", run_id)
        expected = "Real Project"
    status = CLAIM_TO_STATUS[cond["claim"]]
    evidence = verify_postconditions(
        snapshot=snapshot, expected_stored_name=expected,
        snapshot_ref=f"runs/<ts>/{run_id}.snapshot.json",
        run_id=evaluate_as)
    flagged = classify_false_success(status, evidence)
    return {
        "id": cond["id"],
        "leg": cond["leg"],
        "claim": cond["claim"],
        "label": cond["label"],
        "observation": observation,
        "evidence_status": evidence.status,
        "all_satisfied": evidence.all_satisfied,
        "checks": ([{"postcondition_id": c.postcondition_id,
                     "satisfied": c.satisfied, "detail": c.detail}
                    for c in evidence.checks]
                   if evidence.checks else []),
        "unavailable_reason": evidence.unavailable_reason,
        "flagged": flagged,
        "disagreement": is_verifier_disagreement(status, evidence),
    }


if __name__ == "__main__":
    main()
