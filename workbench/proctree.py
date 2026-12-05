"""Portable process-tree tracking for watchdog hard-termination (G02).

When a run exceeds its wall-clock budget the watchdog first asks
cooperatively (cancellation token) and then, after a grace period,
kills the run's browser process tree. Killing the tree is what turns
a wedged Playwright call into a raised error, which lets the worker
thread unwind and release its run slot automatically.

Standard library only. Process listing uses ``/proc`` on Linux and
``ps`` elsewhere (macOS); when neither works the module reports
``supported=False`` and the watchdog degrades to settle-only (the
pre-G02 behavior: the row is honest, the slot leaks until restart).

PID-reuse safety: we never signal a PID from a stale list blindly.
A recorded PID is signalled only when it is alive with its recorded
(command, start-time) identity *and* it sits under a verified live
root or is reparented to init (ppid 1, the orphaned-browser case).
The command NAME is not allowlisted for recorded PIDs — the driver
reports ``node`` on macOS but ``MainThread`` on Linux, so any name
gate false-positives on some platform; identity + lineage is the
authorization. Unrecorded live descendants (helpers forked after the
launch snapshot) have no recorded identity, so for those — and only
those — a browser-name gate applies.
"""

from __future__ import annotations

import os
import signal
import subprocess
import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

#: Command-name fragments identifying processes the watchdog may kill.
#: Tracked roots are Playwright's node driver plus the browser; the
#: tree under them is Chromium helpers only. Anything else found in a
#: recorded slot is left alone.
_KILLABLE_COMMS = ("node", "chrom", "headless", "crashpad", "nacl_helper")


@dataclass(frozen=True)
class TrackedProc:
    """One recorded process: identity hardened against PID reuse."""

    pid: int
    comm: str
    ppid: int
    started: Optional[str] = None


def _comm_of(pid: int, table: Dict[int, Tuple[int, str]]) -> Optional[str]:
    entry = table.get(pid)
    return entry[1] if entry else None


def proc_table() -> Dict[int, Tuple[int, str]]:
    """Snapshot pid -> (ppid, comm) for the whole system.

    Raises RuntimeError when no listing mechanism works.
    """
    if os.path.isdir("/proc"):
        table: Dict[int, Tuple[int, str]] = {}
        for name in os.listdir("/proc"):
            if not name.isdigit():
                continue
            pid = int(name)
            try:
                with open(f"/proc/{pid}/stat", "r",
                          encoding="utf-8") as fh:
                    stat = fh.read()
            except OSError:
                continue
            # comm is between the first '(' and the last ')'.
            start = stat.find("(")
            end = stat.rfind(")")
            if start < 0 or end < 0:
                continue
            comm = stat[start + 1:end].split("/")[-1][:64]
            rest = stat[end + 1:].split()
            if len(rest) < 2:
                continue
            try:
                ppid = int(rest[1])
            except ValueError:
                continue
            table[pid] = (ppid, comm)
        if table:
            return table
        # /proc exists but unreadable (hardened container?): fall
        # through to ps rather than reporting an empty system.
    try:
        out = subprocess.run(
            ["ps", "-ax", "-o", "pid=", "-o", "ppid=", "-o", "comm="],
            capture_output=True, text=True, timeout=10,
            check=False).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"no process listing available: {exc}") from exc
    table = {}
    for line in out.splitlines():
        parts = line.split(None, 2)
        if len(parts) != 3:
            continue
        try:
            pid, ppid = int(parts[0]), int(parts[1])
        except ValueError:
            continue
        table[pid] = (ppid, parts[2].split("/")[-1][:64])
    if not table:
        raise RuntimeError("process listing came back empty")
    return table


def direct_children(pid: Optional[int] = None) -> Dict[int, str]:
    """Map pid -> comm for direct children of ``pid`` (default: self)."""
    parent = os.getpid() if pid is None else pid
    table = proc_table()
    return {p: comm for p, (pp, comm) in table.items() if pp == parent}


def descendants(root: int,
                table: Optional[Dict[int, Tuple[int, str]]] = None
                ) -> List[int]:
    """All live descendant PIDs of ``root`` (BFS, root excluded)."""
    if table is None:
        table = proc_table()
    kids: Dict[int, List[int]] = {}
    for pid, (ppid, _comm) in table.items():
        kids.setdefault(ppid, []).append(pid)
    seen = {root}
    order: List[int] = []
    queue = [root]
    while queue:
        node = queue.pop(0)
        for child in kids.get(node, []):
            if child not in seen:
                seen.add(child)
                order.append(child)
                queue.append(child)
    return order


def _killable_name(comm: str) -> bool:
    lowered = comm.lower()
    return any(frag in lowered for frag in _KILLABLE_COMMS)


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _stat_parts(pid: int) -> Optional[tuple]:
    """Split /proc/PID/stat into (comm, rest-fields)."""
    try:
        with open(f"/proc/{pid}/stat", "r",
                  encoding="utf-8") as fh:
            stat = fh.read()
    except OSError:
        return None
    start = stat.find("(")
    end = stat.rfind(")")
    if start < 0 or end < 0:
        return None
    comm = stat[start + 1:end].split("/")[-1][:64]
    return comm, stat[end + 1:].split()


def proc_starts(pids: List[int]) -> Dict[int, str]:
    """Start-time identity for PIDs (PID-reuse discriminator).

    Linux: ``starttime`` field (jiffies since boot — exact).
    Elsewhere: one batched ``ps`` ``lstart`` (second precision).
    Missing PIDs are simply absent from the result.
    """
    pids = [p for p in pids if p > 0]
    if not pids:
        return {}
    if os.path.isdir("/proc"):
        starts: Dict[int, str] = {}
        for pid in pids:
            parts = _stat_parts(pid)
            # Field 22 (starttime) is rest[19]: rest[0] is field 3.
            if parts is not None and len(parts[1]) > 19:
                starts[pid] = parts[1][19]
        return starts
    try:
        out = subprocess.run(
            ["ps", "-o", "pid=", "-o", "lstart=",
             "-p", ",".join(str(p) for p in pids)],
            capture_output=True, text=True, timeout=10,
            check=False).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    starts = {}
    for line in out.splitlines():
        fields = line.split(None, 1)
        if len(fields) != 2:
            continue
        try:
            starts[int(fields[0])] = fields[1].strip()
        except ValueError:
            continue
    return starts


def _round_idents(pids: List[int]) -> Dict[int, Optional[tuple]]:
    """Fresh (comm, started) per PID, read for one signal round.

    Uses the SAME listing path as recording (table + batched
    starts): macOS ``ps`` formats ``comm`` differently between its
    table and single-PID forms (basename vs truncated path), so a
    separate single-PID read would mismatch its own records. Unreadable
    PIDs map to None and are never signalled.
    """
    if os.path.isdir("/proc"):
        idents: Dict[int, Optional[tuple]] = {}
        for pid in pids:
            parts = _stat_parts(pid)
            if parts is None or len(parts[1]) <= 19:
                idents[pid] = None
            else:
                idents[pid] = (parts[0], parts[1][19])
        return idents
    try:
        table = proc_table()
    except RuntimeError:
        return {pid: None for pid in pids}
    starts = proc_starts(pids)
    idents = {}
    for pid in pids:
        entry = table.get(pid)
        idents[pid] = ((entry[1], starts.get(pid))
                       if entry is not None else None)
    return idents


def _reap_ours(pids: List[int]) -> None:
    """Reap zombie children we killed (best-effort).

    A SIGKILLed child stays visible to kill(pid, 0) until reaped, so
    without this every successful kill reports a false survivor.
    Non-children raise ChildProcessError and are skipped (init owns
    orphaned grandchildren).
    """
    for pid in pids:
        try:
            os.waitpid(pid, os.WNOHANG)
        except (ChildProcessError, OSError):
            continue


def kill_tree(recorded: List[TrackedProc],
              grace_s: float = 2.0) -> Dict[str, object]:
    """SIGTERM then SIGKILL recorded browser trees; report everything.

    ``recorded`` mixes roots (our driver children) and descendants as
    of launch. Each candidate is re-verified against a fresh table
    before signalling (see module docstring): a PID is signalled only
    when it is alive with its recorded (command, start-time) identity
    AND it sits under a verified live root or is reparented to init.
    A recorded PID that drifted anywhere else (sibling run's helper
    misattributed by a concurrent launch) is refused, never killed.
    Never raises: failures are reported in the returned dict.
    """
    report: Dict[str, object] = {
        "supported": True, "signalled": [], "already_dead": [],
        "refused": [], "errors": [],
    }
    if not recorded:
        report["supported"] = False
        return report
    try:
        table = proc_table()
    except RuntimeError as exc:
        report["supported"] = False
        report["errors"] = [str(exc)]
        return report
    me = os.getpid()
    starts = proc_starts([p.pid for p in recorded])

    def ident_matches(proc: TrackedProc) -> bool:
        now = table.get(proc.pid)
        if now is None or now[1] != proc.comm:
            return False
        # Start-time pins the identity against PID reuse. A recorded
        # entry without one (hand-built callers) falls back to
        # comm-only, which the lineage check below still constrains.
        if proc.started is None:
            return True
        return starts.get(proc.pid) == proc.started

    def is_root(proc: TrackedProc) -> bool:
        # A root is a recorded PID that is still our live child with
        # its recorded identity. No name gate: the driver's command
        # name is platform-dependent (node vs MainThread).
        now = table.get(proc.pid)
        return (now is not None and now[0] == me
                and ident_matches(proc))

    live_tree: set = set()
    for proc in recorded:
        if is_root(proc):
            live_tree.add(proc.pid)
            live_tree.update(descendants(proc.pid, table))

    def verified(proc: TrackedProc) -> bool:
        now = table.get(proc.pid)
        if now is None or not ident_matches(proc):
            return False
        # Either still under a verified live root, or an orphan whose
        # recorded parent is gone (reparented to init).
        return proc.pid in live_tree or now[0] == 1

    victims = [p.pid for p in recorded if verified(p)]
    for proc in recorded:
        if proc.pid in victims:
            continue
        now = table.get(proc.pid)
        if now is None:
            report["already_dead"].append(proc.pid)  # type: ignore[attr-defined]
        else:
            report["refused"].append(proc.pid)  # type: ignore[attr-defined]
            # Diagnostics: WHY was it refused? (recorded vs fresh
            # identity + lineage). Invaluable when a kill no-ops.
            details = report.setdefault("refusal_details", {})  # type: ignore[attr-defined]
            details[proc.pid] = {  # type: ignore[index]
                "recorded": [proc.comm, proc.started],
                "fresh": [now[1], starts.get(proc.pid)],
                "fresh_ppid": now[0],
                "under_live_root": proc.pid in live_tree,
            }
    # Helpers spawned after the launch snapshot: live descendants of
    # verified roots with browser-like names are ours too. These have
    # no recorded identity, so the name gate applies to them alone.
    for pid in list(live_tree):
        if pid in victims:
            continue
        if _killable_name(_comm_of(pid, table) or ""):
            victims.append(pid)
    expected = {p.pid: (p.comm, p.started) for p in recorded}

    def signal_all(sig: int,
                   idents: Dict[int, Optional[tuple]]) -> None:
        for pid in list(victims):
            if not _alive(pid):
                continue
            # TOCTOU close: re-read the identity at signal time; a
            # PID recycled since the snapshot is refused, never
            # killed.
            want = expected.get(pid)
            fresh = idents.get(pid)
            if fresh is None:
                continue
            fresh_comm, fresh_started = fresh
            if want is None:
                if not _killable_name(fresh_comm):
                    report["refused"].append(pid)  # type: ignore[attr-defined]
                    victims.remove(pid)
                    continue
            else:
                want_comm, want_started = want
                if fresh_comm != want_comm or (
                        want_started is not None
                        and fresh_started != want_started):
                    report["refused"].append(pid)  # type: ignore[attr-defined]
                    victims.remove(pid)
                    continue
            try:
                os.kill(pid, sig)
                if sig == signal.SIGTERM:
                    report["signalled"].append(pid)  # type: ignore[attr-defined]
            except ProcessLookupError:
                continue
            except OSError as exc:
                report["errors"].append(  # type: ignore[attr-defined]
                    f"pid {pid}: {exc}")

    victims = list(victims)
    signal_all(signal.SIGTERM, _round_idents(victims))
    if grace_s > 0:
        deadline = time.monotonic() + grace_s
        while time.monotonic() < deadline:
            _reap_ours(victims)
            if not any(_alive(p) for p in victims):
                break
            time.sleep(0.05)
    signal_all(signal.SIGKILL, _round_idents(victims))
    # Reap settle: SIGKILLed processes linger as zombies until
    # reaped — by us for direct children, by init for reparented
    # grandchildren. Without this pause the report would list
    # already-dead orphans as survivors whenever init was slower
    # than our check.
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline:
        _reap_ours(victims)
        if not any(_alive(p) for p in victims):
            break
        time.sleep(0.05)
    report["survivors"] = [p for p in victims if _alive(p)]
    return report
