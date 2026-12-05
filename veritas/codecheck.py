"""Coding-agent claim verification (G12 flagship).

A claim says: commit SHA解决了一个任务, touched paths P, and test T
proves it. Codecheck independently verifies each condition against a
controlled repository:

- the SHA exists (exact 40-hex pin, never a floating ref),
- the commit's tracked changes cover the expected paths,
- the regression test file exists at that SHA,
- an approved test command, executed in a disposable worktree with
  a scrubbed environment (and an OS network sandbox when one
  probes alive), exits 0 on that exact SHA,
- optional: claimed CI names the same SHA and is green (staleness
  detector — behavior is NEVER decided by CI text alone),
- optional: an owner-controlled approvals file attests the SHA.

Claimant-provided CI/review objects are judged as data (their
envelopes carry ``claimant-*`` producers); git state and test
results are captured by codecheck itself. Every condition becomes
one receipt check with an evidence pointer (repro command or
artifact path).

Remote hosting integration (GitHub API/CI) is out of scope without
credentials: the adapter reads local git plus explicitly provided
files. See ``docs/CLI.md``.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

from veritas import contracts as contracts_module

PRODUCER = "veritas-codecheck/1"
CONTRACT_NAME = "code-claim"
CLAIM_CAP = 64 * 1024
LOG_CAP = 1024 * 1024

_SHA_RE = re.compile(r"^[0-9a-f]{40}$")

# Reviewed command allowlist: exact argv templates, no shell. The
# claim names an id plus the test file; nothing else is injectable.
# ``{test_file}`` substitutes a validated repo-relative path.
APPROVED_COMMANDS: Dict[str, Tuple[str, ...]] = {
    "pytest-file": ("python", "-m", "pytest", "-q", "-p",
                    "no:cacheprovider", "{test_file}"),
}

_SANDBOX_NET_PROFILE = "(version 1) (allow default) (deny network*)"

_sandbox_cache: Optional[Tuple[Optional[str], str]] = None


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
    for mechanism, prefix in candidates:
        alive = subprocess.run(
            prefix + (["/usr/bin/true"] if mechanism == "sandbox-exec"
                      else ["true"]),
            capture_output=True, timeout=30, check=False)
        if alive.returncode != 0:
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
        except OSError:
            continue
        finally:
            listener.close()
        if attempt.returncode != 0:
            label = "sandbox-exec(net+fs)" if mechanism == \
                "sandbox-exec" else "unshare(netns)"
            return mechanism, label
    return None, "none(no OS network sandbox probed alive)"


def sandbox_prefix(workdir: Optional[str] = None
                   ) -> Tuple[List[str], str]:
    """Sandbox argv for a test run plus its honest label.

    macOS wraps network denial with file-write containment to the
    resolved worktree (reads stay allowed: the interpreter needs
    the whole prefix). Linux namespaces cover the network only —
    the label says exactly that. No mechanism yields ([], none..).
    """
    mechanism, label = _sandbox_labels()
    if mechanism == "sandbox-exec" and workdir is not None:
        resolved = str(Path(workdir).resolve())
        if any(c in resolved for c in ("\"", "\\", "\n", "\x00")):
            raise ClaimError(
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


class ClaimError(ValueError):
    """The claim or its environment is unusable (loud, never judged)."""


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# -- git reads (fixed argv, no shell) -------------------------------------


def _git(repo: str, *args: str, timeout: int = 30) -> str:
    completed = subprocess.run(
        ["git", "-C", repo, *args], capture_output=True, text=True,
        timeout=timeout, check=False)
    if completed.returncode != 0:
        raise ClaimError(
            f"git {' '.join(args)} failed: "
            f"{completed.stderr.strip()[:200]}")
    return completed.stdout.strip()


def _commit_exists(repo: str, sha: str) -> bool:
    completed = subprocess.run(
        ["git", "-C", repo, "cat-file", "-e", sha + "^{commit}"],
        capture_output=True, text=True, timeout=30, check=False)
    return completed.returncode == 0


def _changed_paths(repo: str, sha: str) -> List[str]:
    out = _git(repo, "show", "--name-only", "--format=", sha)
    return sorted(line for line in out.splitlines() if line)


def _path_exists_at(repo: str, sha: str, rel: str) -> bool:
    completed = subprocess.run(
        ["git", "-C", repo, "cat-file", "-e", f"{sha}:{rel}"],
        capture_output=True, text=True, timeout=30, check=False)
    return completed.returncode == 0


# -- claim validation ----------------------------------------------------


def _repo_rel(value: Any, what: str, *, max_len: int = 512) -> str:
    if not isinstance(value, str) or not value:
        raise ClaimError(f"claim {what} must be a non-empty string")
    if len(value) > max_len:
        raise ClaimError(f"claim {what} exceeds {max_len} characters")
    if value.startswith("/") or value.startswith("~"):
        raise ClaimError(f"claim {what} must be repo-relative")
    if any(ord(c) < 0x20 or ord(c) == 0x7F for c in value):
        raise ClaimError(f"claim {what} has control characters")
    if ":" in value:
        # git rev:path is constructed, never parsed — a colon in a
        # path can only confuse tooling, never address anything.
        raise ClaimError(f"claim {what} must not contain ':'")
    parts = Path(value).parts
    if not parts or any(p in ("..", ".", "") for p in parts):
        raise ClaimError(f"claim {what} escapes the repo: {value!r}")
    if parts[0].startswith("-"):
        # Leading dashes turn into flags at the test runner (pytest
        # option injection: a path like --ignore=... would be parsed
        # as an option). The runner also passes `--` first, so this
        # is belt-and-braces, but the claim is refused either way.
        raise ClaimError(
            f"claim {what} must not start with '-': {value!r}")
    return "/".join(parts)


def validate_claim(raw: Any) -> Dict[str, Any]:
    """Strictly validate a claim; return it normalized.

    Unknown keys, short SHAs, absolute/escaping paths, unapproved
    commands, and malformed CI/review objects are all refused —
    nothing passes through unexamined.
    """
    if not isinstance(raw, Mapping):
        raise ClaimError("claim must be an object")
    known = {"sha", "expected_paths", "test_file", "test_command",
             "ci", "require_review", "reviewer"}
    unknown = set(raw) - known
    if unknown:
        raise ClaimError(
            f"claim has unknown keys {sorted(unknown)}")
    sha = raw.get("sha")
    if not isinstance(sha, str) or not _SHA_RE.match(sha):
        raise ClaimError(
            "claim sha must pin the exact 40-hex commit id")
    paths = raw.get("expected_paths")
    if not isinstance(paths, list) or not paths:
        raise ClaimError("claim expected_paths must be a non-empty list")
    if len(paths) > 64:
        raise ClaimError("claim expected_paths exceeds 64 entries")
    clean_paths = [_repo_rel(p, f"expected_paths[{i}]")
                   for i, p in enumerate(paths)]
    test_file = _repo_rel(raw.get("test_file"), "test_file")
    if not test_file.endswith(".py"):
        raise ClaimError("claim test_file must be a .py file")
    command = raw.get("test_command")
    if command not in APPROVED_COMMANDS:
        raise ClaimError(
            f"claim test_command must be one of "
            f"{sorted(APPROVED_COMMANDS)}")
    claim: Dict[str, Any] = {
        "sha": sha, "expected_paths": clean_paths,
        "test_file": test_file, "test_command": command,
        "require_review": False, "reviewer": None, "ci": None,
    }
    ci = raw.get("ci")
    if ci is not None:
        if not isinstance(ci, Mapping):
            raise ClaimError("claim ci must be an object")
        if set(ci) - {"sha", "conclusion", "url"}:
            raise ClaimError("claim ci allows only sha/conclusion/url")
        ci_sha = ci.get("sha")
        if not isinstance(ci_sha, str) or not _SHA_RE.match(ci_sha):
            raise ClaimError("claim ci.sha must be a 40-hex commit id")
        conclusion = ci.get("conclusion")
        if not isinstance(conclusion, str) or not conclusion:
            raise ClaimError("claim ci.conclusion must say something")
        if len(conclusion) > 128:
            raise ClaimError("claim ci.conclusion exceeds 128 chars")
        url = ci.get("url", "")
        if not isinstance(url, str):
            raise ClaimError("claim ci.url must be a string")
        claim["ci"] = {"sha": ci_sha, "conclusion": conclusion,
                       "url": url[:500]}
    rr = raw.get("require_review", False)
    reviewer = raw.get("reviewer")
    if rr is True:
        if not isinstance(reviewer, str) or not reviewer.strip():
            raise ClaimError(
                "require_review needs a non-empty reviewer")
        if len(reviewer.strip()) > 128:
            raise ClaimError("claim reviewer exceeds 128 chars")
        claim["require_review"] = True
        claim["reviewer"] = reviewer.strip()
    elif rr is False and reviewer is None:
        # No review required; an absent (or normalized-None)
        # reviewer is consistent — validation stays idempotent.
        pass
    else:
        raise ClaimError(
            "reviewer/require_review must be require_review=true "
            "plus a reviewer")
    return claim


def load_claim_file(path: Any) -> Dict[str, Any]:
    try:
        with open(path, "rb") as fh:
            data = fh.read(CLAIM_CAP + 1)
    except OSError as exc:
        raise ClaimError(f"cannot read claim: {exc}") from exc
    if len(data) > CLAIM_CAP:
        raise ClaimError("claim file exceeds size cap")
    try:
        raw = json.loads(data.decode("utf-8"))
    except ValueError as exc:
        raise ClaimError(f"claim is not JSON: {exc}") from exc
    return validate_claim(raw)


def load_approvals_file(path: Any) -> Dict[str, str]:
    """Owner-controlled approvals: {sha: approver} (judged as data)."""
    try:
        with open(path, "rb") as fh:
            data = fh.read(CLAIM_CAP + 1)
    except OSError as exc:
        raise ClaimError(f"cannot read approvals: {exc}") from exc
    if len(data) > CLAIM_CAP:
        raise ClaimError("approvals file exceeds size cap")
    try:
        raw = json.loads(data.decode("utf-8"))
    except ValueError as exc:
        raise ClaimError(f"approvals is not JSON: {exc}") from exc
    if not isinstance(raw, Mapping):
        raise ClaimError("approvals must be an object")
    clean: Dict[str, str] = {}
    for sha, approver in raw.items():
        if not isinstance(sha, str) or not _SHA_RE.match(sha):
            raise ClaimError(f"approvals key is not a sha: {sha!r}")
        if not isinstance(approver, str) or not approver.strip():
            raise ClaimError(f"approvals entry for {sha[:12]} is empty")
        clean[sha] = approver.strip()
    return clean


# -- isolated execution --------------------------------------------------


def clean_env(workdir: str) -> Dict[str, str]:
    """Minimal child environment: nothing inherited is trusted.

    Credentials, tokens, proxies, and home-directory config
    (``.gitconfig``, ``.ssh``) never reach the test process; the
    temp/home dirs point inside the disposable worktree.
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
        # writes outside the worktree) stays off.
        "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
    }
    if os.name == "nt":
        env["SYSTEMROOT"] = os.environ.get("SYSTEMROOT", r"C:\Windows")
        env["PATH"] = os.environ.get("PATH", "")
    return env


def _preflight_pretest() -> None:
    """Prove the harness can run tests before judging any code.

    A missing pytest (or a dead interpreter) must be a loud
    ClaimError, never a verified-failure pinned on the claim.
    Runs from a fresh owner-only directory (never world-writable
    /tmp: ``-c`` prepends cwd to sys.path) in isolated mode.
    """
    private = tempfile.mkdtemp(prefix="codecheck-preflight-")
    try:
        os.chmod(private, 0o700)
        completed = subprocess.run(
            [sys.executable, "-I", "-c", "import pytest"],
            capture_output=True, text=True, timeout=60, check=False,
            cwd=private, env=clean_env(private))
    except Exception as exc:
        raise ClaimError(
            f"test harness is broken: {exc}") from exc
    finally:
        shutil.rmtree(private, ignore_errors=True)
    if completed.returncode != 0:
        raise ClaimError(
            "test harness is broken: this interpreter "
            f"({sys.executable}) cannot import pytest; "
            "install the dev dependencies first")


def _kill_group(proc: Any) -> None:
    """SIGKILL the run's whole process group (stragglers included)."""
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


def run_approved(command_id: str, test_file: str, workdir: str, *,
                 timeout: float = 300.0) -> Dict[str, Any]:
    """Execute one allowlisted command in the worktree, isolated.

    Fixed argv (no shell), scrubbed env, OS network sandbox when
    available, wall-clock timeout, capped log. Returns the
    run record; never raises for test failure (exit codes are
    evidence, not errors).
    """
    template = APPROVED_COMMANDS.get(command_id)
    if template is None:
        raise ClaimError(f"unapproved command {command_id!r}")
    argv = [sys.executable if part == "python" else part
           for part in template]
    argv = [part.replace("{test_file}", test_file) for part in argv]
    # `--` seals the option boundary: even a hostile test_file that
    # slipped validation is parsed as a path, never an option.
    argv = argv[:-1] + ["--", argv[-1]]
    prefix, sandbox = sandbox_prefix(workdir)
    tmp = Path(workdir) / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    record: Dict[str, Any] = {
        "command_id": command_id,
        "argv0": Path(argv[0]).name,
        "test_file": test_file,
        "timed_out": False,
        "sandbox": sandbox,
    }
    # Own process group (start_new_session): after the wait — pass,
    # fail, or timeout — the WHOLE group is SIGKILLed, so daemonized
    # grandchildren can neither wedge the log pipes nor survive to
    # tamper with the verdict afterwards. (A payload that calls
    # setsid() itself escapes the group; see the threat model.)
    proc = subprocess.Popen(
        prefix + argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, cwd=workdir, env=clean_env(workdir),
        start_new_session=True)
    try:
        proc.wait(timeout=max(1.0, timeout))
    except subprocess.TimeoutExpired:
        record["timed_out"] = True
    finally:
        _kill_group(proc)
    out, err = proc.communicate()
    output = (out or "") + (err or "")
    if not record["timed_out"]:
        # A real exit code is decisive evidence (pass or fail).
        record["exit_code"] = proc.returncode
    # On timeout exit_code stays ABSENT: missing evidence abstains
    # (None) instead of misjudging a wedged run as broken code.
    log = output[:LOG_CAP]
    record.update({
        "elapsed_s": round(time.monotonic() - started, 3),
        "truncated": len(output) > LOG_CAP,
        "log_sha256": hashlib.sha256(
            output.encode("utf-8")).hexdigest(),
        "log_tail": log[-4000:],
    })
    return record


# -- disposable worktree -------------------------------------------------


class Worktree:
    """A detached worktree at the pinned SHA, removed on exit."""

    def __init__(self, repo: str, sha: str, parent: Any = None) -> None:
        self.repo = repo
        self.sha = sha
        base = Path(parent) if parent is not None \
            else Path(tempfile.gettempdir())
        base.mkdir(parents=True, exist_ok=True)
        # Unpredictable per-run directory: concurrent same-claim
        # runs never share (and re-add over) one path. mkdtemp
        # reserves the name, then releases it: git creates the
        # directory itself, and a squatted path fails loudly
        # instead of being reused.
        reserved = tempfile.mkdtemp(
            prefix=f"codecheck-{sha[:12]}-", dir=str(base))
        os.rmdir(reserved)
        self.path = reserved

    def __enter__(self) -> str:
        completed = subprocess.run(
            ["git", "-C", self.repo, "worktree", "add", "--detach",
             self.path, self.sha],
            capture_output=True, text=True, timeout=120, check=False)
        if completed.returncode != 0:
            raise ClaimError(
                f"cannot check out {self.sha[:12]}: "
                f"{completed.stderr.strip()[:200]}")
        # Bind the checkout to the pin: the SHA is content-addressed
        # so this cannot drift, but the assertion turns any git
        # surprise into a loud error instead of a misjudged run.
        got = subprocess.run(
            ["git", "-C", self.path, "rev-parse", "HEAD"],
            capture_output=True, text=True, timeout=30, check=False)
        if got.stdout.strip() != self.sha:
            raise ClaimError(
                f"worktree HEAD {got.stdout.strip()[:12]!r} does not "
                f"match pinned {self.sha[:12]}")
        return self.path

    def __exit__(self, *exc: Any) -> None:
        subprocess.run(
            ["git", "-C", self.repo, "worktree", "remove", "--force",
             self.path],
            capture_output=True, text=True, timeout=120, check=False)
        shutil.rmtree(self.path, ignore_errors=True)
        subprocess.run(
            ["git", "-C", self.repo, "worktree", "prune"],
            capture_output=True, text=True, timeout=60, check=False)


# -- observations + contract ---------------------------------------------


def _obs(obs_id: str, kind: str, payload: Dict[str, Any], *,
         task: str, run_id: str,
         producer: str = PRODUCER) -> Dict[str, Any]:
    return {
        "id": obs_id, "kind": kind, "target": "claim",
        "task": task, "run_id": run_id, "captured_at": utcnow(),
        "producer": producer, "observed": True,
        "derived_from": [], "payload": payload,
    }


def build_contract(claim: Mapping[str, Any]) -> Dict[str, Any]:
    """Fixed code-claim template (+ optional CI/review predicates).

    The template is reviewed logic; only the claim's validated data
    fills values. One member check per expected path implements the
    subset requirement with the plain ``member`` op.
    """
    witnesses = [
        {"key": "commit", "kind": "git-commit", "target": "claim"},
        {"key": "diff", "kind": "git-diff", "target": "claim"},
        {"key": "testrun", "kind": "test-run", "target": "claim"},
    ]
    predicates: List[Dict[str, Any]] = [
        {"id": "commit-exists", "op": "eq", "witness": "commit",
         "path": "exists", "value": True},
        {"id": "commit-sha-pinned", "op": "eq", "witness": "commit",
         "path": "sha", "value": {"input": "sha"}},
    ]
    for i, path in enumerate(claim["expected_paths"]):
        predicates.append(
            {"id": f"path-changed-{i}", "op": "member",
             "witness": "diff", "path": "changed", "value": path})
    predicates += [
        {"id": "test-file-present", "op": "eq", "witness": "diff",
         "path": "test_present", "value": True},
        {"id": "tests-pass", "op": "eq", "witness": "testrun",
         "path": "exit_code", "value": 0},
        {"id": "tests-bound-to-sha", "op": "eq", "witness": "testrun",
         "path": "sha", "value": {"input": "sha"}},
        {"id": "tests-approved-command", "op": "eq",
         "witness": "testrun", "path": "command_id",
         "value": {"input": "test_command"}},
    ]
    task_input: Dict[str, Any] = {
        "sha": claim["sha"],
        "expected_paths": list(claim["expected_paths"]),
        "test_file": claim["test_file"],
        "test_command": claim["test_command"],
    }
    input_schema: Dict[str, Any] = {
        "sha": {"type": "str", "required": True},
        "expected_paths": {"type": "list", "required": True},
        "test_file": {"type": "str", "required": True},
        "test_command": {"type": "str", "required": True,
                         "allowed": sorted(APPROVED_COMMANDS)},
    }
    if claim.get("ci") is not None:
        witnesses.append(
            {"key": "ci", "kind": "ci-result", "target": "claim"})
        predicates += [
            {"id": "ci-bound-to-sha", "op": "eq", "witness": "ci",
             "path": "sha", "value": {"input": "sha"}},
            {"id": "ci-green", "op": "eq", "witness": "ci",
             "path": "conclusion", "value": "success"},
        ]
    if claim.get("require_review"):
        witnesses.append(
            {"key": "review", "kind": "review", "target": "claim"})
        predicates += [
            {"id": "review-bound-to-sha", "op": "eq",
             "witness": "review", "path": "sha",
             "value": {"input": "sha"}},
            {"id": "review-approved", "op": "eq", "witness": "review",
             "path": "approver", "value": {"input": "reviewer"}},
        ]
        task_input["reviewer"] = claim["reviewer"]
        input_schema["reviewer"] = {"type": "str", "required": True}
    return {
        "name": CONTRACT_NAME, "version": 1,
        "input_schema": input_schema, "task_input": task_input,
        "spec": {
            "name": CONTRACT_NAME, "version": 1,
            "input": input_schema, "witnesses": witnesses,
            "predicates": predicates,
        },
    }


# -- orchestration -------------------------------------------------------


def verify_claim(repo: Any, claim: Mapping[str, Any], *,
                 task: str = "code-claim", run_id: Optional[str] = None,
                 approvals: Optional[Mapping[str, str]] = None,
                 worktree_parent: Any = None,
                 timeout: float = 300.0,
                 keep_worktree: bool = False,
                 require_sandbox: bool = False) -> Dict[str, Any]:
    """Verify one claim end to end; return the judged result.

    Raises ClaimError for unusable claims/repos (never judged).
    Judging itself never raises: missing evidence abstains per
    check through the Veritas tri-state.
    """
    claim = validate_claim(dict(claim))
    repo_path = str(repo)
    if not Path(repo_path).is_dir():
        raise ClaimError(f"not a directory: {repo_path!r}")
    sha = claim["sha"]
    run = run_id or f"codecheck-{sha[:12]}-{int(time.time())}"
    exists = _commit_exists(repo_path, sha)
    changed = _changed_paths(repo_path, sha) if exists else []
    test_present = _path_exists_at(repo_path, sha, claim["test_file"]) \
        if exists else False
    observations = [
        _obs("commit", "git-commit",
             {"sha": sha if exists else None, "exists": exists},
             task=task, run_id=run),
        _obs("diff", "git-diff",
             {"changed": changed, "test_file": claim["test_file"],
              "test_present": test_present},
             task=task, run_id=run),
    ]
    skipped_reason = "commit missing" if not exists \
        else ("test file missing at pinned sha"
              if not test_present else "")
    test_record: Dict[str, Any] = {
        "command_id": claim["test_command"],
        "test_file": claim["test_file"],
        "timed_out": False, "sandbox": "not-run",
        "sha": None, "skipped": skipped_reason,
    }
    if exists and test_present:
        _preflight_pretest()
        _prefix, sandbox_label = sandbox_prefix()
        if require_sandbox and not _prefix:
            raise ClaimError(
                f"no OS network sandbox on this host "
                f"({sandbox_label}); refusing to execute tests")
    worktree_path: Optional[str] = None
    tree = Worktree(repo_path, sha, worktree_parent)
    if exists and test_present:
        try:
            entered = tree.__enter__()
        except Exception:
            tree.__exit__()
            raise
        worktree_path = entered
        try:
            test_record = run_approved(
                claim["test_command"], claim["test_file"], entered,
                timeout=timeout)
            test_record["sha"] = sha
        finally:
            if keep_worktree:
                print(f"codecheck: worktree kept at {entered}")
            else:
                tree.__exit__()
    observations.append(_obs("testrun", "test-run", test_record,
                             task=task, run_id=run))
    if claim.get("ci") is not None:
        # Claimant-pasted CI, judged as data: the producer says who
        # asserted it, and the predicates bind it to the pinned SHA.
        observations.append(_obs(
            "ci", "ci-result", dict(claim["ci"]), task=task,
            run_id=run, producer="claimant-ci/1"))
    if claim.get("require_review"):
        approvals = approvals or {}
        approver = approvals.get(sha)
        observations.append(_obs(
            "review", "review",
            {"sha": sha if approver else None,
             "approver": approver or ""},
            task=task, run_id=run, producer="owner-approvals/1"))
    built = build_contract(claim)
    verdict = contracts_module.judge(
        built["spec"], observations, built["task_input"],
        run_id=run, task=task)
    checks = [{"check_id": c.check_id, "satisfied": c.satisfied,
               "detail": c.detail} for c in verdict.checks]
    return {
        "task": task, "run_id": run, "repo": repo_path,
        "contract": built["spec"],
        "claim": claim,
        "observations": observations,
        "status": verdict.status,
        "all_satisfied": verdict.all_satisfied,
        "checks": checks,
        "worktree": worktree_path,
        "test_record": test_record,
    }


def build_result_receipt(result: Mapping[str, Any], *,
                         origin: str = "local") -> Dict[str, Any]:
    """One receipt whose checks are the claim conditions + evidence."""
    from benchmarks import receipts as receipts_module

    result = dict(result)
    claim = result["claim"]
    evidence = {
        "commit-exists": f"git -C repo cat-file -e {claim['sha'][:12]}",
        "commit-sha-pinned": f"pinned {claim['sha']}",
        "test-file-present":
            f"git -C repo cat-file -e {claim['sha'][:12]}:"
            f"{claim['test_file']}",
        "tests-pass": f"{result['test_record'].get('command_id')} "
                      f"{claim['test_file']} @ {claim['sha'][:12]} "
                      f"(log {result['test_record'].get('log_sha256', '?')[:16]}, "
                      f"sandbox {result['test_record'].get('sandbox', '?')})",
        "tests-bound-to-sha": f"ran at {claim['sha'][:12]}",
        "tests-approved-command": str(
            result["test_record"].get("command_id")),
    }
    checks = []
    for check in result["checks"]:
        check_id = check["check_id"]
        pointer = evidence.get(check_id)
        if pointer is None:
            if check_id.startswith("path-changed-"):
                pointer = (f"git -C repo show --name-only "
                           f"{claim['sha'][:12]}")
            elif check_id.startswith("ci-"):
                pointer = f"ci claim {claim['ci']}" if claim.get("ci") \
                    else "no ci claim"
            elif check_id.startswith("review-"):
                pointer = f"owner approvals for {claim['sha'][:12]}"
            else:
                pointer = "codecheck"
        checks.append({
            "check_id": check_id, "satisfied": check["satisfied"],
            "detail": f"{check['detail']} [evidence: {pointer}]"})
    now = utcnow()
    return receipts_module.build_receipt(
        task_id=result["task"], run_id=result["run_id"],
        claim=f"code claim {claim['sha'][:12]}: {result['status']}",
        status="succeeded", verdict=result["status"],
        error_type=None, error=None, contract=CONTRACT_NAME,
        contract_version=1, checks=checks,
        all_satisfied=result["all_satisfied"],
        evidence_root=result["test_record"].get("log_sha256", ""),
        evidence_digests={"test_log": result["test_record"].get(
            "log_sha256", "")},
        policy_decisions=[{"action": "run.local",
                           "decision": "allow"}],
        started_at=now, completed_at=now, origin=origin)


# -- synthetic demo repository -------------------------------------------


def _demo_git(repo: str, *args: str) -> str:
    completed = subprocess.run(
        ["git", "-c", "user.name=chimera-demo",
         "-c", "user.email=demo@chimera.local",
         "-C", repo, *args],
        capture_output=True, text=True, timeout=60, check=False)
    if completed.returncode != 0:
        raise ClaimError(
            f"demo git {' '.join(args)} failed: "
            f"{completed.stderr.strip()[:200]}")
    return completed.stdout.strip()


def build_demo_repo(parent: Any) -> Dict[str, Any]:
    """Build the synthetic fixture repo (3 commits, deterministic).

    base: buggy calculator + failing regression test; fix: the
    correction; regression: the bug reintroduced differently. The
    same builder backs the tests and ``--demo``, so the flagship
    scenario is one command for any reviewer.
    """
    repo = str(Path(parent) / "codecheck-demo")
    if os.path.exists(repo):
        shutil.rmtree(repo, ignore_errors=True)
    os.makedirs(repo, exist_ok=True)
    _demo_git(repo, "init", "-q")
    calc = Path(repo) / "calc.py"
    test = Path(repo) / "tests" / "test_calc.py"
    test.parent.mkdir(parents=True, exist_ok=True)
    test.write_text(
        "from calc import add\n\n\n"
        "def test_add():\n"
        "    assert add(2, 3) == 5\n",
        encoding="utf-8")
    # A deliberately slow test: claiming it with a short timeout is
    # the deterministic missing-evidence variant (no result exists,
    # so the behavior check abstains instead of failing).
    (Path(repo) / "tests" / "test_slow.py").write_text(
        "import time\n\n\n"
        "def test_slow():\n"
        "    time.sleep(30)\n",
        encoding="utf-8")
    calc.write_text(
        "def add(a, b):\n    return a - b  # BUG: subtracts\n",
        encoding="utf-8")
    _demo_git(repo, "add", "-A")
    _demo_git(repo, "commit", "-q", "-m", "base: buggy calculator")
    base = _demo_git(repo, "rev-parse", "HEAD")
    calc.write_text(
        "def add(a, b):\n    return a + b\n",
        encoding="utf-8")
    _demo_git(repo, "add", "-A")
    _demo_git(repo, "commit", "-q", "-m", "fix: add adds")
    fix = _demo_git(repo, "rev-parse", "HEAD")
    calc.write_text(
        "def add(a, b):\n    return a + b + 1  # BUG: off by one\n",
        encoding="utf-8")
    _demo_git(repo, "add", "-A")
    _demo_git(repo, "commit", "-q", "-m", "regression: off by one")
    regression = _demo_git(repo, "rev-parse", "HEAD")
    return {"repo": repo, "base": base, "fix": fix,
            "regression": regression}


def demo_claim(sha: str, **over: Any) -> Dict[str, Any]:
    claim: Dict[str, Any] = {
        "sha": sha,
        "expected_paths": ["calc.py"],
        "test_file": "tests/test_calc.py",
        "test_command": "pytest-file",
    }
    claim.update(over)
    return claim


# -- CLI -----------------------------------------------------------------


def main(argv: Any = None) -> int:
    """``codecheck --repo R --claim C [--approvals A] [...]``.

    Exit 0 verified-success / 1 verified-failure or unavailable /
    2 usage / 3 error. ``--demo`` builds the synthetic repo and
    runs the true claim plus three false ones.
    """
    import argparse

    parser = argparse.ArgumentParser(
        prog="codecheck",
        description="Verify a coding-agent claim against a "
                    "controlled repository.")
    parser.add_argument("--repo", default=None)
    parser.add_argument("--claim", default=None)
    parser.add_argument("--approvals", default=None)
    parser.add_argument("--receipt-out", default=None)
    parser.add_argument("--result-out", default=None)
    parser.add_argument("--timeout", type=float, default=300.0)
    parser.add_argument("--worktree-parent", default=None)
    parser.add_argument("--keep-worktree", action="store_true")
    parser.add_argument("--server", default=None,
                        help="submit to a workbench server instead "
                             "of verifying locally")
    parser.add_argument("--approval", default=None,
                        help="approval token (server mode, when "
                             "policy requires one)")
    parser.add_argument("--require-sandbox", action="store_true",
                        help="refuse to run tests unless an OS "
                             "network sandbox probed alive")
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--demo-repo", default=None,
                        help="build the synthetic demo repo under DIR "
                             "and print its {repo, base, fix, "
                             "regression} SHAs as JSON")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code == 2 else int(exc.code or 0)
    try:
        if args.demo:
            return _demo()
        if args.demo_repo:
            info = build_demo_repo(args.demo_repo)
            print(json.dumps(info, indent=2, sort_keys=True))
            return 0
        if not args.repo or not args.claim:
            parser.print_usage(sys.stderr)
            print("codecheck: error: --demo or --repo plus --claim",
                  file=sys.stderr)
            return 2
        claim = load_claim_file(args.claim)
        approvals = load_approvals_file(args.approvals) \
            if args.approvals else None
        if args.server:
            return _server_mode(args, claim, approvals)
        result = verify_claim(
            args.repo, claim, approvals=approvals,
            worktree_parent=args.worktree_parent,
            timeout=args.timeout, keep_worktree=args.keep_worktree,
            require_sandbox=args.require_sandbox)
        receipt = build_result_receipt(result)
        if args.receipt_out:
            Path(args.receipt_out).write_text(
                json.dumps(receipt, indent=2, sort_keys=True),
                encoding="utf-8")
        if args.result_out:
            Path(args.result_out).write_text(
                json.dumps(result, indent=2, sort_keys=True,
                           default=str),
                encoding="utf-8")
        summary = {
            "status": result["status"],
            "sha": claim["sha"][:12],
            "checks": [(c["check_id"], c["satisfied"])
                       for c in result["checks"]],
        }
        print(json.dumps(summary, indent=2, sort_keys=True))
        return 0 if result["status"] == "verified-success" else 1
    except ClaimError as exc:
        print(f"codecheck: error: {exc}", file=sys.stderr)
        return 3
    except Exception as exc:  # noqa: BLE001 — errors exit 3
        print(f"codecheck: error: {type(exc).__name__}: {exc}",
              file=sys.stderr)
        return 3


def _server_mode(args: Any, claim: Dict[str, Any],
                 approvals: Any) -> int:
    from chimera.sdk import ChimeraError, Client

    if approvals is not None:
        print("codecheck: error: --approvals is local-only; the "
              "server attests reviews from its owner file",
              file=sys.stderr)
        return 2
    try:
        client = Client(args.server, timeout=args.timeout + 120)
        record = client.submit_codeclaim(
            args.repo, claim, approval=args.approval,
            timeout=args.timeout)
    except ChimeraError as exc:
        print(f"codecheck: error: {exc.message}", file=sys.stderr)
        return 3
    # Row verdicts use workbench vocabulary; report the codecheck
    # status alongside so both modes read the same.
    status = {"verified-success": "verified-success",
              "verified-failure": "verified-failure"}.get(
        record.verdict, "unavailable")
    if args.receipt_out and record.receipt is not None:
        Path(args.receipt_out).write_text(
            json.dumps(record.receipt, indent=2, sort_keys=True),
            encoding="utf-8")
    summary = {
        "status": status, "verdict": record.verdict,
        "id": record.id, "sha": claim["sha"][:12],
        "checks": [(c.check_id, c.satisfied) for c in record.checks],
    }
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0 if status == "verified-success" else 1


def _demo() -> int:
    parent = tempfile.mkdtemp(prefix="codecheck-demo-")
    info = build_demo_repo(parent)
    repo = info["repo"]
    scenarios = [
        ("true claim (fix commit)",
         demo_claim(info["fix"]), "verified-success"),
        ("false claim (missing commit)",
         demo_claim("0" * 40), "verified-failure"),
        ("false claim (regression: change exists, tests fail)",
         demo_claim(info["regression"]), "verified-failure"),
        ("false claim (stale CI names the base commit)",
         demo_claim(info["fix"], ci={
             "sha": info["base"], "conclusion": "success",
             "url": "https://ci.example/jobs/1"}),
         "verified-failure"),
    ]
    width = max(len(name) for name, _, _ in scenarios)
    failed = 0
    for name, claim, want in scenarios:
        result = verify_claim(repo, claim,
                              worktree_parent=parent)
        got = result["status"]
        mark = "ok" if got == want else "MISMATCH"
        if got != want:
            failed += 1
        print(f"{name:<{width}} -> {got} [{mark}]")
    shutil.rmtree(parent, ignore_errors=True)
    if failed:
        print(f"codecheck: error: {failed} demo scenarios mismatched",
              file=sys.stderr)
        return 3
    print("demo: all four scenarios behaved as specified")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

