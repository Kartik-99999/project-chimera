"""M4-G03 battery: termination, slot recovery, fencing, bounds.

- A genuinely noncooperative worker (ignores the token, sleeps)
  gets its ROW settled, its SLOT reclaimed, its late writes
  fenced, and the NEXT job runs — no manual release, no restart.
- Child-table writes refuse terminal rows (B4); progress touches
  are guarded; artifact/CSV reads are capped and streamed (B5).
- Isolated runs carry CPU/file-size/process-count (+Linux AS)
  ceilings with enforcement proofs, not just labels.
- Filesystem containment is proven both directions on macOS and
  honestly labeled elsewhere; daemonized grandchildren are
  reaped (no orphans).
"""

import os
import subprocess
import sys
import time

import pytest

from tests.test_g02_bounds import (
    _executor,
    _ok_project,
    _submit,
    _wait_terminal,
)
from tools import sandbox as sandbox_module
from workbench.store import Store


def _record(**kw):
    base = {"workflow_id": "create-project", "driver": "chimera",
            "scenario_id": "S-NORM", "project_name": "Demo"}
    base.update(kw)
    return base


# -- slot reclamation -------------------------------------------------


def test_noncooperative_wedge_recovers_slot_and_next_runs(
        tmp_path, monkeypatch):
    store = Store(tmp_path / "w.db")
    try:
        def wedge_forever(name, **kwargs):
            time.sleep(3600)
            raise AssertionError("unreachable")

        monkeypatch.setattr("workbench.executor.create_project",
                            wedge_forever)
        ex = _executor(store, tmp_path / "wb", max_workers=1,
                       max_queued=2, run_timeout_s=0.5,
                       kill_grace_s=0.2, await_worker_s=1.0)
        wedged = _submit(ex)
        record = _wait_terminal(store, wedged, timeout=15)
        assert record["status"] == "failed"
        assert record["error_type"] == "RunTimeoutError"
        # The monitor reclaims the slot (bounded wait), and the
        # abandoned thread is reported — not hidden.
        deadline = time.time() + 15
        while time.time() < deadline:
            health = ex.workers()
            if health["slots_held"] == 0 and \
                    wedged in health["abandoned"]:
                break
            time.sleep(0.05)
        else:
            raise AssertionError(
                f"slot never reclaimed: {ex.workers()}")
        # A subsequent job runs on the reclaimed slot.
        monkeypatch.setattr("workbench.executor.create_project",
                            _ok_project)
        nxt = _submit(ex)
        assert _wait_terminal(store, nxt, timeout=30)["status"] == \
            "succeeded"
        # Exactly-once accounting: nothing minted, nothing negative.
        # The worker releases its slot in a finally AFTER settling
        # the row _wait_terminal just observed, so wait (bounded)
        # for the release instead of asserting inside that race
        # window (flaked once on a loaded CI runner, run
        # 49012554673 leg 3.9; same-SHA sibling run green).
        deadline = time.time() + 15
        while time.time() < deadline:
            if ex.workers()["slots_held"] == 0:
                break
            time.sleep(0.05)
        else:
            raise AssertionError(
                f"slot never released: {ex.workers()}")
        assert ex.workers()["slots_held"] == 0
        assert store.count_open_executions() == 0
        # M4: the ghost's live registries are dropped (token, tree,
        # cancel deadline) — only the tiny abandoned id lingers.
        assert wedged not in ex._tokens
        assert wedged not in ex._tracked
        assert wedged not in ex._cancel_at
    finally:
        store.close()


def test_late_finish_writes_nothing_after_settle(tmp_path):
    """B4 at the worker level: a late _finish is fully fenced."""
    from benchmarks.observer import ActionLog

    store = Store(tmp_path / "w.db")
    try:
        # Executor first: its constructor reaps pre-existing open
        # rows (restart recovery), which would settle our fixture.
        ex = _executor(store, tmp_path / "wb")
        exec_id = store.create_execution(_record(status="running"))
        store.replace_verification(exec_id, [
            {"check_id": "P1", "satisfied": True,
             "detail": "original"}])
        assert store.complete_execution_if_open(exec_id, {
            "status": "failed", "verdict": "verified-failure",
            "completed_at": "t", "error": "settled first"}) is True
        ex._finish(exec_id, {"driver": "chimera", "trace_path": None,
                             "observation": {},
                             "error": "late arrival"},
                   time.monotonic(), {"started_at": "t"},
                   ActionLog(run_id=exec_id), "file:///d",
                   {"verify": None, "expected": "Demo"})
        got = store.get_execution(exec_id)
        assert got["status"] == "failed"
        assert got["error"] == "settled first"
        assert [(c["check_id"], c["satisfied"])
                for c in got["checks"]] == [("P1", True)]
        # M2: no contradictory judge/verdict events either.
        assert store.list_events(exec_id)["total"] == 0
    finally:
        store.close()


def test_pause_resume_refuse_settled_rows(tmp_path):
    """H1: pause/resume/expiry cannot resurrect terminal rows."""
    from workbench.executor import Executor

    store = Store(tmp_path / "w.db")
    try:
        ex = Executor(store, root=tmp_path / "wb",
                      chimera_factory=_ok_project)
        exec_id = store.create_execution(_record(
            workflow_id="studio:x", status="running"))

        class _Token:
            def pause(self, seconds):
                pass

            def resume(self):
                pass

            def request(self, reason):
                pass

        ex._tokens[exec_id] = _Token()
        assert store.transition_execution(
            exec_id, ("running",), "paused") is True
        assert store.get_execution(exec_id)["status"] == "paused"
        assert store.transition_execution(
            exec_id, ("paused",), "running") is True
        # Now settle terminal and prove every flavor refuses.
        assert store.complete_execution_if_open(exec_id, {
            "status": "failed", "verdict": "verified-failure",
            "completed_at": "t"}) is True
        assert store.transition_execution(
            exec_id, ("running",), "paused") is False
        assert store.transition_execution(
            exec_id, ("paused",), "running") is False
        assert ex.pause(exec_id) is False
        assert ex.resume(exec_id) is False
        ex._expire_pause(exec_id)  # must not raise, must not flip
        assert store.get_execution(exec_id)["status"] == "failed"
        # Nonsense transitions fail closed, never write.
        assert store.transition_execution(
            exec_id, (), "running") is False
        assert store.transition_execution(
            exec_id, ("failed",), "bogus") is False
    finally:
        store.close()


def test_fenced_child_writes_refuse_terminal_rows(tmp_path):
    """B4 at the store level: True on open, False on terminal."""
    store = Store(tmp_path / "w.db")
    try:
        open_id = store.create_execution(_record(status="running"))
        assert store.replace_verification_if_open(open_id, [
            {"check_id": "P1", "satisfied": True,
             "detail": "ok"}]) is True
        assert store.replace_actions_if_open(open_id, [
            {"seq": 0, "action_type": "click",
             "outcome": "ok"}]) is True
        assert store.touch_progress_if_open(
            open_id, "{}") is True
        shut_id = store.create_execution(_record(status="failed"))
        assert store.replace_verification_if_open(shut_id, [
            {"check_id": "P9", "satisfied": False,
             "detail": "late"}]) is False
        assert store.replace_actions_if_open(shut_id, [
            {"seq": 0, "action_type": "click",
             "outcome": "ok"}]) is False
        assert store.touch_progress_if_open(
            shut_id, "{}") is False
        assert store.touch_progress_if_open(
            "missing", "{}") is False
        got = store.get_execution(shut_id)
        assert got["checks"] == [] and got["actions"] == []
        # The row's own progress is untouched by the refused touch.
        assert store.get_execution(open_id)["progress"] == {}
    finally:
        store.close()


# -- resource ceilings --------------------------------------------------


def test_rlimits_recorded_and_positive_runs(tmp_path):
    workdir = sandbox_module.mkdtemp_owned("m4g03-rlimit-")
    record = sandbox_module.run_isolated(
        [sys.executable, "-I", "-c", "print('positive')"],
        workdir, timeout=30)
    assert record.get("exit_code") == 0
    assert record["log_tail"].strip() == "positive"
    limits = record["limits"]
    assert limits["cpu_s"] >= 120
    assert limits["fsize_b"] > 0 and limits["nproc"] >= 64
    if sys.platform.startswith("linux"):
        assert limits["as_b"] and limits["unsupported"] == []
    else:
        assert limits["as_b"] is None
        assert "as" in limits["unsupported"]


def test_fsize_cap_stops_big_scratch_writes(tmp_path):
    workdir = sandbox_module.mkdtemp_owned("m4g03-fsize-")
    record = sandbox_module.run_isolated(
        [sys.executable, "-I", "-c",
         "open('big.bin','wb').write(b'x'*(3*1024*1024))"],
        workdir, timeout=30, rlimits={"fsize_b": 1024 * 1024})
    assert record.get("exit_code") != 0  # SIGXFSZ / EFBIG
    size = os.path.getsize(os.path.join(workdir, "big.bin"))
    assert size <= 1024 * 1024, size


def test_cpu_cap_kills_spinners_fast(tmp_path):
    workdir = sandbox_module.mkdtemp_owned("m4g03-cpu-")
    record = sandbox_module.run_isolated(
        [sys.executable, "-I", "-c", "while True: pass"],
        workdir, timeout=60, rlimits={"cpu_s": 2})
    assert record["timed_out"] is False  # ceiling fired, not wall
    assert record.get("exit_code") != 0
    assert record["elapsed_s"] < 30, record["elapsed_s"]


def test_nproc_cap_contains_fork_pressure(tmp_path):
    # Small absolute cap: bites whether the kernel counts per-user
    # or per-process children (either way 12 accumulating sleepers
    # exceed 8). Child-local only — the rest of the system keeps
    # its own limits.
    workdir = sandbox_module.mkdtemp_owned("m4g03-nproc-")
    probe = os.path.join(workdir, "forkprobe.py")
    with open(probe, "w", encoding="utf-8") as fh:
        fh.write(
            "import subprocess, sys\n"
            "fails = 0\nkids = []\n"
            "for _ in range(12):\n"
            "    try:\n"
            "        kids.append(subprocess.Popen(\n"
            "            [sys.executable, '-c',\n"
            "             'import time; time.sleep(5)']))\n"
            "    except OSError:\n"
            "        fails += 1\n"
            "for kid in kids:\n"
            "    kid.kill()\n"
            "    kid.wait()\n"
            "print('fork-fails:', fails)\n"
            "sys.exit(0 if fails else 3)\n")
    record = sandbox_module.run_isolated(
        [sys.executable, "-I", probe],
        workdir, timeout=60, rlimits={"nproc": 8})
    assert record.get("exit_code") == 0, record
    assert "fork-fails:" in record["log_tail"]


@pytest.mark.skipif(not sys.platform.startswith("linux"),
                    reason="RLIMIT_AS unenforced on macOS "
                           "(unsupported label asserted instead)")
def test_as_cap_contains_big_allocations(tmp_path):
    workdir = sandbox_module.mkdtemp_owned("m4g03-as-")
    record = sandbox_module.run_isolated(
        [sys.executable, "-I", "-c", "bytearray(400*1024*1024)"],
        workdir, timeout=30, rlimits={"as_b": 128 * 1024 * 1024})
    assert record.get("exit_code") != 0


def test_rlimit_overrides_validated_loudly(tmp_path):
    """M6: garbage/negative overrides raise, never mis-record."""
    workdir = sandbox_module.mkdtemp_owned("m4g03-rlimit-bad-")
    with pytest.raises(sandbox_module.SandboxError):
        sandbox_module.run_isolated(
            [sys.executable, "-I", "-c", "pass"], workdir,
            timeout=30, rlimits={"cpu_s": "bogus"})
    with pytest.raises(sandbox_module.SandboxError):
        sandbox_module.run_isolated(
            [sys.executable, "-I", "-c", "pass"], workdir,
            timeout=30, rlimits={"nproc": -1})


def test_binary_output_escaped_never_dropped(tmp_path):
    """M7: undecodable bytes surface as escapes with the exit code."""
    workdir = sandbox_module.mkdtemp_owned("m4g03-binary-")
    record = sandbox_module.run_isolated(
        [sys.executable, "-I", "-c",
         "import sys; sys.stdout.buffer.write(b'\\xff\\xfeOK')"],
        workdir, timeout=30)
    assert record.get("exit_code") == 0, record
    assert "OK" in record["log_tail"]
    assert "\\x" in record["log_tail"], record["log_tail"]


def test_setsid_escape_returns_promptly(tmp_path):
    """M8: a setsid-escaped pipe holder cannot wedge the run."""
    workdir = sandbox_module.mkdtemp_owned("m4g03-setsid-")
    probe = os.path.join(workdir, "escapee.py")
    with open(probe, "w", encoding="utf-8") as fh:
        fh.write(
            "import os\n"
            "pid = os.fork()\n"
            "if pid == 0:\n"
            "    os.setsid()\n"  # new session: group kill misses it
            "    import time\n"
            "    time.sleep(5)\n"  # holds the stdout pipe meanwhile
            "    os._exit(0)\n"
            "print('escaped')\n")
    record = sandbox_module.run_isolated(
        [sys.executable, "-I", probe], workdir, timeout=60)
    assert record.get("exit_code") == 0, record
    assert "escaped" in record["log_tail"]
    assert record["elapsed_s"] < 30, record["elapsed_s"]


def test_fsize_cap_is_per_file_not_aggregate(tmp_path):
    """M1 pin: the kernel caps each file, not their total."""
    workdir = sandbox_module.mkdtemp_owned("m4g03-fsize-n-")
    record = sandbox_module.run_isolated(
        [sys.executable, "-I", "-c",
         "for i in range(5):\n"
         "    open(f'f{i}.bin','wb').write(b'x'*(900*1024))"],
        workdir, timeout=60, rlimits={"fsize_b": 1024 * 1024})
    assert record.get("exit_code") == 0, record
    total = sum(os.path.getsize(os.path.join(workdir, f"f{i}.bin"))
                for i in range(5))
    assert total > 1024 * 1024, total  # aggregate NOT capped


def test_isolated_runs_survive_thread_contention(tmp_path):
    """H2: concurrent run_isolated calls all complete (no wedge)."""
    import threading as threading_module

    workdir = sandbox_module.mkdtemp_owned("m4g03-contend-")
    results = []
    errors = []

    def _one(index):
        try:
            record = sandbox_module.run_isolated(
                [sys.executable, "-I", "-c",
                 f"print('worker-{index}')"],
                workdir, timeout=60)
            results.append(record.get("exit_code"))
        except Exception as exc:  # noqa: BLE001 — collected
            errors.append(exc)

    threads = [threading_module.Thread(target=_one, args=(i,))
               for i in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=120)
    assert errors == []
    assert results == [0] * 8, results


def test_oversized_output_truncates_without_breaking(tmp_path):
    workdir = sandbox_module.mkdtemp_owned("m4g03-bigout-")
    record = sandbox_module.run_isolated(
        [sys.executable, "-I", "-c",
         "import sys; sys.stdout.write('y'*(5*1024*1024))"],
        workdir, timeout=60)
    assert record.get("exit_code") == 0
    assert record["truncated"] is True
    assert len(record["log_tail"]) == 4000
    assert len(record["log_sha256"]) == 64


# -- containment probes --------------------------------------------------


def test_filesystem_containment_or_honest_label(tmp_path):
    """macOS: outside writes fail AND inside writes pass. Elsewhere:
    the label must not claim file containment it lacks."""
    mechanism, _ = sandbox_module._sandbox_labels()
    workdir = sandbox_module.mkdtemp_owned("m4g03-fs-")
    outside = os.path.join(tmp_path, "escape.txt")
    inner = os.path.join(workdir, "inner.txt")
    if mechanism == "sandbox-exec":
        record = sandbox_module.run_isolated(
            [sys.executable, "-I", "-c",
             f"open({outside!r}, 'w').write('x')"],
            workdir, timeout=30)
        assert record.get("exit_code") != 0, record
        assert not os.path.exists(outside)
        record = sandbox_module.run_isolated(
            [sys.executable, "-I", "-c",
             f"open({inner!r}, 'w').write('y')"],
            workdir, timeout=30)
        assert record.get("exit_code") == 0, record
        assert open(inner).read() == "y"
    else:
        _, label = sandbox_module.sandbox_prefix(workdir)
        assert "fs" not in label, label  # no overclaim


def test_daemonized_grandchildren_are_reaped(tmp_path):
    marker = f"m4g03-orphan-{os.getpid()}"
    workdir = sandbox_module.mkdtemp_owned("m4g03-orphan-")
    script = ("import subprocess, sys; "
              "subprocess.Popen([sys.executable, '-c', "
              f"'import time; time.sleep(60)  # {marker}']); "
              "print('spawned')")
    record = sandbox_module.run_isolated(
        [sys.executable, "-I", "-c", script], workdir, timeout=30)
    assert record.get("exit_code") == 0, record

    def _survivors():
        out = subprocess.run(
            ["ps", "-e", "-o", "args="], capture_output=True,
            timeout=10)
        text = out.stdout.decode("utf-8", "replace")
        return [line for line in text.splitlines()
                if marker in line and "ps -e" not in line]

    deadline = time.time() + 10
    while time.time() < deadline and _survivors():
        time.sleep(0.1)
    assert _survivors() == [], "grandchild survived the group kill"
