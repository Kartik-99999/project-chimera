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
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_SANDBOX_NET_PROFILE = "(version 1) (allow default) (deny network*)"

_sandbox_cache: Optional[Tuple[Optional[str], str]] = None

LOG_CAP = 1024 * 1024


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


def run_isolated(argv: List[str], workdir: str, *,
                 timeout: float = 300.0) -> Dict[str, Any]:
    """Run fixed argv contained: own process group, scrubbed env,
    OS sandbox when one probes alive, wall-clock timeout, capped
    log. Returns {exit_code?, timed_out, elapsed_s, sandbox,
    truncated, log_sha256, log_tail}; exit_code is ABSENT when no
    result exists (callers abstain, never misjudge).
    """
    prefix, sandbox = sandbox_prefix(workdir)
    tmp = Path(workdir) / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    record: Dict[str, Any] = {"timed_out": False, "sandbox": sandbox}
    started = time.monotonic()
    # Own process group (start_new_session): after the wait — pass,
    # fail, or timeout — the WHOLE group is SIGKILLed, so daemonized
    # grandchildren can neither wedge the log pipes nor survive to
    # tamper afterwards. (A payload calling setsid() itself escapes
    # the group; see the threat model.)
    proc = subprocess.Popen(
        prefix + list(argv), stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, text=True, cwd=workdir,
        env=clean_env(workdir), start_new_session=True)
    try:
        proc.wait(timeout=max(1.0, timeout))
    except subprocess.TimeoutExpired:
        record["timed_out"] = True
    finally:
        kill_group(proc)
    out, err = proc.communicate()
    output = (out or "") + (err or "")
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
