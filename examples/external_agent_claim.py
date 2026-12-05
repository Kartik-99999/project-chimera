#!/usr/bin/env python3
"""Minimal external-agent integration (standard library only).

An outside agent proposes an action (here: the synthetic
``create-project`` demo task), submits it to a Chimera server over the
documented HTTP API, and receives back an independently calculated
verdict plus a portable receipt — without importing any Chimera code
and without credentials.

The verdict is computed server-side from independent observations;
this script never judges anything itself: it only submits, polls,
and displays what the server decided.

Usage:
    chimera serve --port 8130 &          # or: python -m workbench.server
    python3 examples/external_agent_claim.py --server http://127.0.0.1:8130

Exit codes: 0 a verdict was calculated, 1 infra failure.
"""

import argparse
import json
import sys
import urllib.error
import urllib.parse
import urllib.request

API = "/api/workbench"


def _call(base, method, path, body=None, timeout=30.0):
    data = None
    headers = {}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(base + API + path, data=data,
                                 method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return res.status, json.loads(res.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            payload = json.loads(exc.read().decode("utf-8"))
        except ValueError:
            payload = {"error": str(exc)}
        return exc.code, payload


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Submit a claim, receive an independent verdict.")
    parser.add_argument("--server", default="http://127.0.0.1:8130")
    parser.add_argument("--project-name", default="ExternalWidget")
    parser.add_argument("--timeout", type=float, default=300.0)
    args = parser.parse_args(argv)
    base = args.server.rstrip("/")

    status, health = _call(base, "GET", "/health")
    if status != 200:
        print(f"cannot reach Chimera at {base}: {health}",
              file=sys.stderr)
        return 1

    # 1. Propose the action (a synthetic demo task: no credentials,
    #    no network, no side effects outside the local browser).
    status, created = _call(base, "POST", "/executions", {
        "workflow_id": "create-project", "driver": "chimera",
        "params": {"project_name": args.project_name,
                   "scenario": "normal"}})
    if status == 503:
        print("server busy (admission bound); retry later",
              file=sys.stderr)
        return 1
    if status != 201:
        print(f"submit rejected ({status}): {created}",
              file=sys.stderr)
        return 1
    exec_id = created["id"]
    print(f"submitted claim as run {exec_id}")

    # 2. Poll for the independently calculated verdict.
    import time

    deadline = time.monotonic() + max(1.0, args.timeout)
    record = None
    while True:
        status, body = _call(base, "GET", f"/executions/{exec_id}")
        if status != 200:
            print(f"run vanished ({status}): {body}", file=sys.stderr)
            return 1
        record = body["execution"]
        if record["status"] not in ("queued", "running"):
            break
        if time.monotonic() >= deadline:
            print(f"run still {record['status']} after "
                  f"{args.timeout}s", file=sys.stderr)
            return 1
        time.sleep(0.5)

    verdict = record.get("verdict", "?")
    print(f"independent verdict: {verdict}")
    for check in record.get("checks", []):
        satisfied = check.get("satisfied")
        mark = ("pass" if satisfied is True else
                "fail" if satisfied is False else "undecided")
        print(f"  {check.get('check_id')}: {mark} — "
              f"{check.get('detail', '')}")
    failure = record.get("failure")
    if failure:
        print(f"failure location: {failure.get('stage')}: "
              f"{failure.get('reason')}")

    # 3. Fetch the portable receipt + offline export.
    status, export = _call(base, "GET", f"/executions/{exec_id}/export")
    if status == 200:
        receipt = export.get("receipt") or {}
        print(f"receipt claim: {receipt.get('claim', '(none)')} "
              f"[signed: {bool(receipt.get('signer'))}]")
        print(f"export format: {export.get('format')} "
              f"(bundle: {'present' if export.get('bundle') else 'absent'})")
        if export.get("bundle"):
            print("The bundle replays offline: "
                  "chimera replay <materialized-dir>")
    else:
        print(f"export unavailable ({status}): {export}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
