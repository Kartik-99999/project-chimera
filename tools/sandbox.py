"""Operator sandbox primitives (shared by codecheck and shell tools).

Moved here from ``veritas.codecheck`` in G15: scrubbed child
environments, OS network-sandbox probing with a negative control,
per-run file-write containment on macOS, process-group lifecycle,
and the isolated-run core. Platforms without a sandbox get an
explicit ``none(...)`` label — never silent unsandboxed execution
presented as contained.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_SANDBOX_NET_PROFILE = "(version 1) (allow default) (deny network*)"

_sandbox_cache: Optional[Tuple[Optional[str], str]] = None

LOG_CAP = 1024 * 1024

#: Default per-process resource ceilings for isolated runs. CPU
#: tracks the wall timeout (floor 120 s); file writes are capped
#: PER FILE (RLIMIT_FSIZE cannot bound aggregate scratch — see
#: the residual note on run_isolated); address space is
#: Linux-only (macOS ignores RLIMIT_AS — recorded, not claimed).
#: Process count is RELATIVE: RLIMIT_NPROC counts the whole user,
#: so a fixed default would break busy machines — the cap is
#: live-count + headroom (floor 64), resolved per run;
#: uncountable platforms skip it (recorded).
RLIMIT_FSIZE_B = 512 * 1024 * 1024
RLIMIT_NPROC_HEADROOM = 64
RLIMIT_NPROC_FLOOR = 64
RLIMIT_AS_B = 2 * 1024 * 1024 * 1024
RLIMIT_CPU_FLOOR_S = 120
RLIMIT_CPU_GRACE_S = 60

#: Per-stream retained CHARS while draining (2 MB chars per
#: stream; the stored log still caps at LOG_CAP with the tail).
#: Worst case ~8 MB per stream of wide chars — still bounded.
DRAIN_CAP = 2 * LOG_CAP


def _drain_pipe(stream: Any, box: List[str]) -> None:
    """Read a child pipe to EOF, retaining at most DRAIN_CAP."""
    kept = 0
    try:
        while True:
            chunk = stream.read(65536)
            if not chunk:
                return
            if kept < DRAIN_CAP:
                room = DRAIN_CAP - kept
                box.append(chunk[:room])
                kept += len(box[-1])
    except (OSError, ValueError):
        return
    finally:
        try:
            stream.close()
        except (OSError, ValueError):
            pass


def _current_proc_count() -> Optional[int]:
    """Live process count (overestimates: all users, safe side)."""
    proc = Path("/proc")
    if proc.is_dir():
        try:
            return sum(1 for entry in proc.iterdir()
                       if entry.name.isdigit())
        except OSError:
            return None
    try:
        out = subprocess.run(
            ["ps", "-e", "-o", "pid="], capture_output=True,
            timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    try:
        return len(out.stdout.decode("utf-8", "replace").split())
    except ValueError:
        return None


class SandboxError(ValueError):
    """The run cannot be contained on this host/shape (loud)."""


def _sandbox_labels() -> Tuple[Optional[str], str]:
    """Probe the OS network sandbox, positive AND negative control.

    Returns (mechanism, label). The negative control binds a
    loopback listener in THIS process and requires a sandboxed
    child to FAIL to connect — a neutered sandbox reports as
    absent, never as effective. Cached per process (~200 ms once).
    """
    global _sandbox_cache
    if _sandbox_cache is not None:
        return _sandbox_cache
    _sandbox_cache = _probe_sandbox()
    return _sandbox_cache


def _probe_sandbox() -> Tuple[Optional[str], str]:
    import socket

    candidates: List[Tuple[str, List[str]]] = []
    if shutil.which("sandbox-exec") is not None:
        candidates.append((
            "sandbox-exec",
            ["sandbox-exec", "-p", _SANDBOX_NET_PROFILE]))
    if shutil.which("unshare") is not None:
        candidates.append(("unshare", ["unshare", "-n", "-r"]))
    failures: List[str] = []
    for mechanism, prefix in candidates:
        alive = subprocess.run(
            prefix + (["/usr/bin/true"] if mechanism == "sandbox-exec"
                      else ["true"]),
            capture_output=True, timeout=30, check=False)
        if alive.returncode != 0:
            failures.append(
                f"{mechanism}: spawn failed "
                f"(exit {alive.returncode}: "
                f"{alive.stderr.decode('utf-8', 'replace').strip()[:160]})")
            continue
        # Negative control: a listener WE hold must be unreachable
        # from inside the sandbox.
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            port = listener.getsockname()[1]
            attempt = subprocess.run(
                prefix + [sys.executable, "-I", "-c",
                          "import socket; socket.create_connection("
                          f"('127.0.0.1', {port}), timeout=5)"],
                capture_output=True, timeout=30, check=False)
        except OSError as exc:
            failures.append(f"{mechanism}: probe setup failed ({exc})")
            continue
        finally:
            listener.close()
        if attempt.returncode != 0:
            label = "sandbox-exec(net+fs)" if mechanism == \
                "sandbox-exec" else "unshare(netns)"
            return mechanism, label
        failures.append(
            f"{mechanism}: negative control FAILED (sandboxed "
            f"child reached loopback listener)")
    detail = "; ".join(failures) if failures else "no candidates"
    return None, f"none(no OS network sandbox probed alive: {detail})"


def sandbox_prefix(workdir: Optional[str] = None
                   ) -> Tuple[List[str], str]:
    """Sandbox argv for a run plus its honest label.

    macOS wraps network denial with file-write containment to the
    resolved workdir (reads stay allowed: the interpreter needs
    the whole prefix). Linux namespaces cover the network only —
    the label says exactly that. No mechanism yields ([], none..).
    """
    mechanism, label = _sandbox_labels()
    if mechanism == "sandbox-exec" and workdir is not None:
        resolved = str(Path(workdir).resolve())
        if any(c in resolved for c in ("\"", "\\", "\n", "\x00")):
            raise SandboxError(
                f"workdir {resolved!r} cannot be sandboxed safely")
        profile = ("(version 1) (allow default) (deny network*) "
                   "(deny file-write*) "
                   f"(allow file-write* (subpath \"{resolved}\")) "
                   "(allow file-write* (literal \"/dev/null\"))")
        return ["sandbox-exec", "-p", profile], label
    if mechanism == "sandbox-exec":
        return (["sandbox-exec", "-p", _SANDBOX_NET_PROFILE],
                "sandbox-exec(net)")
    if mechanism == "unshare":
        return ["unshare", "-n", "-r"], label
    return [], label


def clean_env(workdir: str) -> Dict[str, str]:
    """Minimal child environment: nothing inherited is trusted.

    Credentials, tokens, proxies, and home-directory config
    (``.gitconfig``, ``.ssh``) never reach the child process; the
    temp/home dirs point inside the disposable workdir.
    """
    tmp = str(Path(workdir) / "tmp")
    env = {
        "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
        "HOME": tmp,
        "TMPDIR": tmp,
        "TEMP": tmp,
        "TMP": tmp,
        "LANG": "C",
        "LC_ALL": "C",
        "TZ": "UTC",
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONHASHSEED": "0",
        # Third-party plugins autoload into every pytest run; the
        # blessed corpus is plain asserts, so the extra TCB (and its
        # writes outside the workdir) stays off.
        "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
    }
    if os.name == "nt":
        env["SYSTEMROOT"] = os.environ.get("SYSTEMROOT", r"C:\Windows")
        env["PATH"] = os.environ.get("PATH", "")
    return env


def kill_group(proc: Any) -> None:
    """SIGKILL a run's whole process group (stragglers included)."""
    import signal

    try:
        if os.name == "nt":
            proc.kill()
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        pass
    try:
        proc.kill()
    except OSError:
        pass


def _rlimit_preexec(cpu_s: int, fsize_b: int,
                    nproc: Optional[int], as_b: Optional[int]):
    """Build the child's post-fork limiter.

    Runs after fork, before exec, in a possibly-threaded parent —
    so the child body is unrolled straight-line setrlimit calls
    with pre-bound ints: no list building, no loops, no imports,
    nothing that can wedge on a sibling thread's lock. Each call
    is best-effort (platform variance); the record states the
    PLAN, and the battery proves enforcement where claimed.

    Residual (M4-G03 H2): fork-with-threads + preexec is the only
    stdlib rlimit path, and CPython calls it unsafe. Worst case is
    a pre-exec wedged child — bounded by the wall timeout, SIGKILLed
    as a group, and reported as a failed run (loud, never silent).
    """
    import resource

    def _apply(_set=resource.setrlimit,
               _cpu=(resource.RLIMIT_CPU, cpu_s),
               _fsize=(resource.RLIMIT_FSIZE, fsize_b),
               _core=(resource.RLIMIT_CORE, 0),
               _nproc=(resource.RLIMIT_NPROC, nproc),
               _aspace=(resource.RLIMIT_AS, as_b)) -> None:
        try:
            _set(_cpu[0], (_cpu[1], _cpu[1]))
        except (ValueError, OSError):
            pass
        try:
            _set(_fsize[0], (_fsize[1], _fsize[1]))
        except (ValueError, OSError):
            pass
        try:
            _set(_core[0], (_core[1], _core[1]))
        except (ValueError, OSError):
            pass
        if _nproc[1] is not None:
            try:
                _set(_nproc[0], (_nproc[1], _nproc[1]))
            except (ValueError, OSError):
                pass
        if _aspace[1] is not None:
            try:
                _set(_aspace[0], (_aspace[1], _aspace[1]))
            except (ValueError, OSError):
                pass

    return _apply


def _rlimit_plan(timeout: float,
                 override: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Resolve ceilings: test overrides or timeout-derived defaults."""
    cpu = max(RLIMIT_CPU_FLOOR_S,
              int(timeout) + RLIMIT_CPU_GRACE_S)
    live = _current_proc_count()
    nproc = (max(RLIMIT_NPROC_FLOOR, live + RLIMIT_NPROC_HEADROOM)
             if live is not None else None)
    plan: Dict[str, Any] = {
        "cpu_s": cpu, "fsize_b": RLIMIT_FSIZE_B,
        "nproc": nproc,
        "as_b": RLIMIT_AS_B if sys.platform.startswith("linux")
        else None,
    }
    if override:
        for key in ("cpu_s", "fsize_b", "nproc", "as_b"):
            if key in override and override[key] is not None:
                try:
                    value = int(override[key])
                except (TypeError, ValueError):
                    raise SandboxError(
                        f"bad rlimit override {key}="
                        f"{override[key]!r}")
                if value < 0:
                    raise SandboxError(
                        f"bad rlimit override {key}={value} "
                        f"(negative)")
                plan[key] = value
    return plan


def run_isolated(argv: List[str], workdir: str, *,
                 timeout: float = 300.0,
                 rlimits: Optional[Dict[str, Any]] = None
                 ) -> Dict[str, Any]:
    """Run fixed argv contained: own process group, scrubbed env,
    OS sandbox when one probes alive, wall-clock timeout, capped
    log, per-process resource ceilings (CPU/file-size/nproc, plus
    address-space on Linux). Returns {exit_code?, timed_out,
    elapsed_s, sandbox, limits, truncated, log_sha256, log_tail};
    exit_code is ABSENT when no result exists (callers abstain,
    never misjudge). ``rlimits`` overrides ceilings (tests).

    Residual: RLIMIT_FSIZE is per FILE — aggregate scratch across
    many files is unbounded by the kernel here. Workdirs are
    single-run owned (codecheck) or operator-scoped (shell tool),
    cleaned with the run; a disk-filling fleet is an operator-
    visible local DoS, not a silent escape. No silent downgrade:
    every record carries its sandbox label + limit plan.
    """
    prefix, sandbox = sandbox_prefix(workdir)
    tmp = Path(workdir) / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    plan = _rlimit_plan(timeout, rlimits)
    unsupported = [] if sys.platform.startswith("linux") else ["as"]
    if plan["nproc"] is None:
        unsupported = [*unsupported, "nproc"]
    if os.name == "nt":
        unsupported = ["cpu", "fsize", "nproc", "as"]
    record: Dict[str, Any] = {
        "timed_out": False, "sandbox": sandbox,
        "limits": {**plan, "unsupported": unsupported},
    }
    started = time.monotonic()
    preexec = None
    if os.name == "posix":
        preexec = _rlimit_preexec(
            int(plan["cpu_s"]), int(plan["fsize_b"]),
            None if plan["nproc"] is None else int(plan["nproc"]),
            None if plan["as_b"] is None else int(plan["as_b"]))
    # Own process group (start_new_session): after the wait — pass,
    # fail, or timeout — the WHOLE group is SIGKILLed, so daemonized
    # grandchildren can neither wedge the log pipes nor survive to
    # tamper afterwards. (A payload calling setsid() itself escapes
    # the group; see the threat model.)
    proc = subprocess.Popen(
        prefix + list(argv), stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, text=True, errors="backslashreplace",
        cwd=workdir, env=clean_env(workdir), start_new_session=True,
        preexec_fn=preexec)
    # Concurrent pipe draining: a chatty child must never block on
    # a full pipe (that wedges runs until the wall timeout).
    # Readers retain up to DRAIN_CAP each and discard the rest —
    # memory stays bounded no matter what the child prints.
    drainers = []
    if proc.stdout is not None and proc.stderr is not None:
        out_box: List[str] = []
        err_box: List[str] = []
        for stream, box in ((proc.stdout, out_box),
                            (proc.stderr, err_box)):
            worker = threading.Thread(
                target=_drain_pipe, args=(stream, box),
                daemon=True)
            worker.start()
            drainers.append(worker)
    try:
        proc.wait(timeout=max(1.0, timeout))
    except subprocess.TimeoutExpired:
        record["timed_out"] = True
    finally:
        kill_group(proc)
    # Bounded teardown: a setsid-escaped grandchild holding a pipe
    # must not stretch cleanup without limit (observed +15s with
    # fixed per-join timeouts). Total budget 5s past the kill;
    # each step spends what remains. Normal path unaffected:
    # joins return at once once the drainers finish.
    deadline = time.monotonic() + 5.0

    def _remaining() -> float:
        return max(0.1, deadline - time.monotonic())

    for worker in drainers:
        worker.join(timeout=_remaining())
    # Close only pipes whose drainer already finished: closing a
    # pipe out from under a blocked read hangs THIS thread
    # instead of unblocking the reader (observed +8s). A drainer
    # still pinned by a setsid-escaped grandchild is left to its
    # daemon thread — output stays memory-bounded (DRAIN_CAP)
    # and the thread dies with the process.
    for worker, stream in zip(drainers,
                              (proc.stdout, proc.stderr)):
        if worker.is_alive() or stream is None:
            continue
        try:
            stream.close()
        except (OSError, ValueError):
            pass
    for worker in drainers:
        worker.join(timeout=_remaining())
    try:
        proc.wait(timeout=_remaining())
    except subprocess.SubprocessError:
        pass
    out = "".join(out_box) if drainers else ""
    err = "".join(err_box) if drainers else ""
    output = out + err
    if not record["timed_out"]:
        record["exit_code"] = proc.returncode
    log = output[:LOG_CAP]
    record.update({
        "elapsed_s": round(time.monotonic() - started, 3),
        "truncated": len(output) > LOG_CAP,
        "log_sha256": hashlib.sha256(
            output.encode("utf-8")).hexdigest(),
        "log_tail": log[-4000:],
    })
    return record


def ensure_tmp(workdir: str) -> str:
    tmp = Path(workdir) / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    return str(tmp)


def mkdtemp_owned(prefix: str) -> str:
    """Fresh owner-only scratch dir (never shared /tmp cwd)."""
    private = tempfile.mkdtemp(prefix=prefix)
    os.chmod(private, 0o700)
    return private
