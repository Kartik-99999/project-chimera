"""Hardened container workers (docker, where supported).

Every container runs: explicit non-root user, read-only base
filesystem, one tmpfs scratch dir, memory + CPU caps, no network,
no host environment, no socket. Commands come from a reviewed
allowlist — arbitrary execution stays disabled even though the
container could hold it. ``verify_isolation`` runs a fixed probe
battery (write/root/net/env/memory) that must all fail closed.

No docker daemon means ``SandboxUnavailable`` (labeled skip, never
a silent fallback to the host). The only residue is the shared
image cache, by design; containers are always removed.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

IMAGE = "python:3.12-slim"
IMAGES = (IMAGE,)
USER = "65534:65534"  # nobody: nogroup, explicit, never root
MEMORY = "64m"
CPUS = "0.5"
SCRATCH = "/scratch"
LOG_CAP = 1024 * 1024

# Reviewed product commands only. Fixture scripts travel to the
# container as stdin BYTES (``python3 -``): no bind mount, so no
# host path is ever shared and no daemon file-sharing quirks
# matter. Plain assert scripts (no pytest in the slim image):
# exit 0 passes.
COMMANDS: Dict[str, tuple] = {
    "python-version": ("python3", "--version"),
    "python-file": ("python3", "-"),
}

FIXTURE_CAP = 64 * 1024

_NAME_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.]{0,63}\Z")


class SandboxError(ValueError):
    pass


class SandboxUnavailable(SandboxError):
    """No container runtime (labeled skip, not failure)."""


def available() -> bool:
    """True when a docker daemon answers (no side effects)."""
    if shutil.which("docker") is None:
        return False
    try:
        completed = subprocess.run(
            ["docker", "info", "--format", "{{.ServerVersion}}"],
            capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return completed.returncode == 0


def _require_runtime() -> None:
    if not available():
        raise SandboxUnavailable(
            "no container runtime answers; container rehearsal "
            "stays disabled on this host")


def ensure_image(image: str = IMAGE, timeout: float = 600.0) -> str:
    """Pull a reviewed image if absent (allowlisted tags only)."""
    if image not in IMAGES:
        raise SandboxError(f"image {image!r} is not reviewed")
    _require_runtime()
    have = subprocess.run(
        ["docker", "image", "inspect", image],
        capture_output=True, timeout=60, check=False)
    if have.returncode == 0:
        return image
    pulled = subprocess.run(
        ["docker", "pull", image], capture_output=True, text=True,
        timeout=max(60.0, timeout), check=False)
    if pulled.returncode != 0:
        raise SandboxError(
            f"cannot pull {image}: "
            f"{pulled.stderr.strip()[:300]}")
    return image


def _base_argv(name: str, image: str,
               memory: str, cpus: str) -> List[str]:
    return ["docker", "run", "--rm", "--interactive", "--name", name,
            "--user", USER, "--read-only",
            "--tmpfs", f"{SCRATCH}:rw,size=64m,exec",
            "--memory", memory, "--cpus", cpus,
            "--network", "none", "--workdir", SCRATCH,
            "--env", "PYTHONDONTWRITEBYTECODE=1",
            "--env", "PYTHONHASHSEED=0",
            image]


def _exec_container(argv: List[str], name: str,
                    timeout: float,
                    stdin_data: Optional[bytes] = None
                    ) -> Dict[str, Any]:
    try:
        completed = subprocess.run(
            argv, input=stdin_data, capture_output=True, text=False,
            timeout=max(5.0, timeout), check=False,
            stdin=None if stdin_data is not None
            else subprocess.DEVNULL)
        raw = (completed.stdout or b"") + (completed.stderr or b"")
        output = raw.decode("utf-8", "replace")
        return {"exit_code": completed.returncode,
                "timed_out": False, "output": output[:LOG_CAP],
                "truncated": len(output) > LOG_CAP}
    except subprocess.TimeoutExpired:
        return {"exit_code": None, "timed_out": True,
                "output": "", "truncated": False}
    finally:
        # Named containers cannot linger: client timeouts, kills,
        # and crashes all converge here (--rm handles the rest).
        subprocess.run(["docker", "rm", "--force", name],
                       capture_output=True, timeout=60, check=False)


def run(command: str, *, fixture_dir: Optional[str] = None,
        test_file: Optional[str] = None,
        image: str = IMAGE, memory: str = MEMORY, cpus: str = CPUS,
        timeout: float = 300.0) -> Dict[str, Any]:
    """Run one allowlisted command in a disposable container."""
    template = COMMANDS.get(command)
    if template is None:
        raise SandboxError(f"unapproved command {command!r}")
    ensure_image(image)
    stdin_data: Optional[bytes] = None
    if command == "python-file":
        if test_file is None or not _NAME_RE.match(test_file):
            raise SandboxError(f"bad fixture name {test_file!r}")
        if fixture_dir is None:
            raise SandboxError(
                "python-file needs a fixture directory")
        script = Path(fixture_dir) / test_file
        try:
            resolved = script.resolve()
            resolved.relative_to(Path(fixture_dir).resolve())
        except (OSError, ValueError):
            raise SandboxError(
                "fixture escapes its directory") from None
        if not resolved.is_file() or resolved.is_symlink():
            raise SandboxError("fixture is not a plain file")
        stdin_data = resolved.read_bytes()
        if len(stdin_data) > FIXTURE_CAP:
            raise SandboxError("fixture exceeds size cap")
    name = f"chimera-{uuid.uuid4().hex[:12]}"
    record = _exec_container(
        _base_argv(name, image, memory, cpus) + list(template),
        name, timeout, stdin_data=stdin_data)
    record.update({"command": command, "image": image,
                   "user": USER, "network": "none",
                   "memory": memory, "cpus": cpus})
    return record


def _probe(argv: List[str], name: str, image: str,
           timeout: float = 120.0) -> Dict[str, Any]:
    return _exec_container(
        _base_argv(name, image, MEMORY, CPUS) + argv, name,
        timeout)


def verify_isolation(image: str = IMAGE) -> Dict[str, Any]:
    """Run the fixed escape-probe battery; every probe must fail
    closed. Returns {check: passed-bool} plus evidence snippets.
    """
    ensure_image(image)
    tag = uuid.uuid4().hex[:8]

    def one(suffix: str, argv: List[str],
            timeout: float = 120.0) -> Dict[str, Any]:
        return _probe(argv, f"chimera-probe-{tag}-{suffix}",
                      image, timeout)

    wrote = one("write", ["sh", "-c", "echo x > /pwned 2>&1"])
    rooted = one("id", ["id", "-u"])
    netted = one("net", ["python3", "-c",
                         "import socket; socket.create_connection("
                         "('8.8.8.8', 53), timeout=5)"])
    env = one("env", ["env"])
    mem = one("mem", ["python3", "-c",
                      "x = bytearray(512 * 1024 * 1024); "
                      "print(len(x))"], timeout=180.0)
    checks = {
        "write_denied": wrote["exit_code"] != 0
        and "Read-only file system" in wrote["output"],
        "non_root": rooted["output"].strip().split()[:1]
        == ["65534"] and rooted["exit_code"] == 0,
        "network_denied": netted["exit_code"] != 0,
        "no_host_env": "WORKBENCH_" not in env["output"]
        and "SSH_AUTH_SOCK" not in env["output"]
        and env["exit_code"] == 0,
        # OOM-killed (137) or interpreter-level failure: either
        # way the 512 MB allocation did not succeed in 64 MB.
        "memory_capped": mem["exit_code"] != 0,
    }
    return {"checks": checks,
            "all_denied": all(checks.values()),
            "evidence": {
                "write_rc": wrote["exit_code"],
                "id_out": rooted["output"].strip()[:40],
                "net_rc": netted["exit_code"],
                "mem_rc": mem["exit_code"],
                "mem_tail": mem["output"][-200:],
            }}
