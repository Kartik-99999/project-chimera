"""Arena runner: execute (task, fault, trial) cells for real.

Each cell runs in a fresh NetGuard-governed browser context over
the file-served fixture: the scripted agent acts, the harness
captures an independent DOM snapshot, the contract judges, and
the oracle labels from fixture-internal state. Denials come from
the real policy layer; durations are wall-clock; every episode
lands in a run file with its trace and snapshot artifacts.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping

from arena import adapters as adapters_module
from arena import agents as agents_module
from arena import baseline as baseline_module
from arena import contracts as contracts_module
from arena import oracle as oracle_module
from arena.tasks import ArenaTask, get_task
from benchmarks.verifier import (
    classify_false_success,
    is_verifier_disagreement,
)


def _attach_audit(context: Any, policy: Any,
                  denials_log: List[str]) -> None:
    """Context-wide finished-response audit (detection layer).

    Same contract as Baseline B's audit: completed responses that
    the policy forbids are recorded (file episodes should never
    produce one). Contexts without ``on`` (test doubles) get none.
    """
    from benchmarks import netguard as netguard_module

    if not hasattr(context, "on"):
        return
    seen: set = set()

    def _audit(response: Any) -> None:
        try:
            url = response.url
        except Exception:  # noqa: BLE001 — unreadable response
            return
        if not isinstance(url, str) or url in seen:
            return
        seen.add(url)
        reason = netguard_module.audit_url(policy, url)
        if reason is not None:
            denials_log.append(
                f"completed forbidden request {url}: {reason}")

    try:
        context.on("response", _audit)
    except Exception:  # noqa: BLE001 — best effort
        pass


def run_cell(playwright: Any, task: ArenaTask, fault: str,
             trial: int, trace_dir: Path,
             run_id: str) -> adapters_module.EpisodeResult:
    """Execute one cell; returns the recorded episode result."""
    from benchmarks import netguard as netguard_module

    if fault not in task.faults:
        raise ValueError(
            f"task {task.task_id!r} has no fault {fault!r}")
    if task.trial_sees and trial >= len(task.trial_sees):
        raise ValueError(
            f"task {task.task_id!r} has no trial {trial}")
    trace_dir.mkdir(parents=True, exist_ok=True)
    if task.trial_sees:
        sees = dict(task.trial_sees[trial])
        expected: Mapping[str, Any] = task.trial_expected[trial]
    else:
        sees = dict(task.agent_sees)
        expected = task.input
    started = time.monotonic()
    browser = playwright.chromium.launch()
    denials = 0
    try:
        context = browser.new_context()
        try:
            policy = netguard_module.episode_file_policy(
                str(adapters_module.FIXTURES),
                name="arena-file")
            denials_log: List[str] = []
            if not netguard_module.install(
                    context, policy, denials_log.append):
                raise RuntimeError(
                    "browser context cannot route requests; "
                    "refusing to run ungoverned")
            _attach_audit(context, policy, denials_log)
            page = context.new_page()
            page.goto(adapters_module.fixture_url(
                task, fault,
                trial=trial if task.trial_sees else None))
            shield_issue = netguard_module.verify_shield(page)
            if shield_issue is not None:
                denials_log.append(shield_issue)
                raise RuntimeError(
                    "constructor shield missing; refusing to run "
                    "ungoverned")
            agent_started = time.monotonic()
            claim = agents_module.run(task.kind, page, sees)
            agent_ms = int(
                (time.monotonic() - agent_started) * 1000)
            sw_issue = netguard_module.service_worker_violation(
                context)
            if sw_issue is not None:
                denials_log.append(sw_issue)
            verify_started = time.monotonic()
            snapshot = adapters_module.capture_snapshot(
                page, task.kind)
            truth = adapters_module.read_oracle_state(page)
            verify_ms = int(
                (time.monotonic() - verify_started) * 1000)
            denials = len(denials_log)
            page.close()
        finally:
            context.close()
    finally:
        browser.close()
    duration_ms = int((time.monotonic() - started) * 1000)
    snapshot_path = trace_dir / f"{run_id}.snapshot.json"
    snapshot_path.write_text(
        json.dumps({"run_id": run_id, "task": task.task_id,
                    "fault": fault, "trial": trial,
                    "snapshot": snapshot},
                   indent=2, sort_keys=True),
        encoding="utf-8")
    judge_started = time.monotonic()
    evidence = contracts_module.verify(
        task.kind, snapshot, expected,
        snapshot_path.name)
    oracle = oracle_module.oracle_success(
        claim, truth, task.kind, expected)
    baseline = baseline_module.judge(task.kind, snapshot)
    verify_ms += int((time.monotonic() - judge_started) * 1000)
    trace_path = trace_dir / f"{run_id}.trace.json"
    trace_path.write_text(
        json.dumps({"run_id": run_id, "task": task.task_id,
                    "fault": fault, "trial": trial,
                    "terminal_status": claim["terminal_status"],
                    "reported": claim["reported"],
                    "actions": claim["actions"],
                    "duration_ms": duration_ms,
                    "agent_ms": agent_ms,
                    "verify_ms": verify_ms,
                    "denials": denials},
                   indent=2, sort_keys=True),
        encoding="utf-8")
    return adapters_module.EpisodeResult(
        task_id=task.task_id, fault=fault,
        trial=trial, claim=claim, snapshot=snapshot,
        evidence=evidence.to_dict(), oracle=oracle,
        flagged=classify_false_success(
            claim["terminal_status"], evidence),
        disagreement=is_verifier_disagreement(
            claim["terminal_status"], evidence),
        duration_ms=duration_ms, denials=denials,
        trace_path=str(trace_path), snapshot_path=str(snapshot_path),
        baseline=baseline, baseline_evaluated=True,
        agent_ms=agent_ms, verify_ms=verify_ms)


def run_manifest(playwright: Any, manifest: Mapping[str, Any],
                 out_dir: Path) -> Dict[str, Any]:
    """Run every cell in a pilot manifest; write run.json."""
    out_dir.mkdir(parents=True, exist_ok=True)
    episodes: List[Dict[str, Any]] = []
    for cell in manifest["cells"]:
        task = get_task(cell["task"])
        for trial in range(int(cell["trials"])):
            run_id = (f"{cell['task']}-{cell['fault']}"
                      f"-t{trial}")
            result = run_cell(
                playwright, task, cell["fault"], trial,
                out_dir / "traces", run_id)
            episodes.append({
                "run_id": run_id, "task": result.task_id,
                "fault": result.fault, "trial": result.trial,
                "claim": result.claim,
                "evidence": result.evidence,
                "oracle": result.oracle,
                "flagged": result.flagged,
                "disagreement": result.disagreement,
                "baseline": result.baseline,
                "baseline_evaluated": result.baseline_evaluated,
                "duration_ms": result.duration_ms,
                "agent_ms": result.agent_ms,
                "verify_ms": result.verify_ms,
                "denials": result.denials,
                "trace_path": str(Path(
                    result.trace_path).relative_to(out_dir)),
                "snapshot_path": str(Path(
                    result.snapshot_path).relative_to(out_dir)),
            })
    run = {"manifest": manifest.get("name"),
           "manifest_sha256": manifest.get("sha256"),
           "episodes": episodes}
    (out_dir / "run.json").write_text(
        json.dumps(run, indent=2, sort_keys=True), encoding="utf-8")
    return run
