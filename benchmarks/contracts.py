"""Versioned verification contracts for workflow judges.

Every workflow-specific judge — the SauceDemo order checks, the lookup
checks, the Studio checks — answers the same question from harness
evidence: *did the independently observed end state satisfy the task's
declared expectations?* This module pins that question to a versioned
contract so judges stay composable, comparable, and replayable:

* :class:`CheckResult` — one named check; ``satisfied`` may be
  ``None`` when the evidence cannot decide it (inconclusive).
* :class:`VerificationResult` — the normalized verdict: status,
  aggregate outcome, checks, and counts for partial-success analysis.
* :func:`judge_contract` — runs a registered judge with input guards
  (evidence present, snapshot bound to the run) and strict output
  validation, so a judge bug surfaces as :class:`ContractError`
  instead of a silent misjudgment.
* :func:`replay_from_disk` — re-runs a judge from stored artifacts
  only, for offline re-verification.

Judges themselves keep their plain ``(snapshot, stages, expected) ->
{"status", "checks"}`` shape and stay free of this module (one-way
dependency); the registry below binds contract names to the adapter
judges. The P1–P3 create-project path in :mod:`benchmarks.verifier`
keeps its own dedicated contract and is NOT in this registry.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

import json as _json

#: Version of the contract schema below. Bump when the normalized
#: shapes change; judges record it on every result they produce.
CONTRACT_VERSION = 1

#: The only statuses a judge may report.
STATUSES = ("verified", "unavailable")

#: Input bounds for judge evidence. Snapshots and stage files are
#: kilobytes in practice; anything past these caps is a corrupt or
#: hostile artifact, and parsing it unbounded risks OOM or
#: runaway recursion. Violations raise ContractError (a verifier
#: failure, never a verdict).
MAX_EVIDENCE_BYTES = 8 * 1024 * 1024
MAX_EVIDENCE_DEPTH = 50

#: Stages-file suffix shared by every adapter loader.
STAGES_SUFFIX = ".stages.json"


class ContractError(ValueError):
    """A judge violated its contract (bad input wiring or output)."""


@dataclass(frozen=True)
class CheckResult:
    """One normalized check: id, tri-state outcome, human detail."""

    check_id: str
    satisfied: Optional[bool]
    detail: str = ""
    evidence_reference: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {"check_id": self.check_id,
                "satisfied": self.satisfied,
                "detail": self.detail,
                "evidence_reference": self.evidence_reference}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "CheckResult":
        if not isinstance(data, Mapping):
            raise ContractError(
                f"check must be a mapping, got {type(data).__name__}")
        check_id = data.get("check_id")
        if not isinstance(check_id, str) or not check_id:
            raise ContractError(
                f"check needs a non-empty string check_id, got "
                f"{check_id!r}")
        satisfied = data.get("satisfied")
        if satisfied is not None and not isinstance(satisfied, bool):
            raise ContractError(
                f"check {check_id!r}: satisfied must be true/false/null, "
                f"got {satisfied!r}")
        detail = data.get("detail", "")
        if not isinstance(detail, str):
            raise ContractError(
                f"check {check_id!r}: detail must be a string, got "
                f"{type(detail).__name__}")
        evidence_reference = data.get("evidence_reference", "")
        if not isinstance(evidence_reference, str):
            raise ContractError(
                f"check {check_id!r}: evidence_reference must be a "
                f"string, got {type(evidence_reference).__name__}")
        return cls(check_id=check_id, satisfied=satisfied,
                   detail=detail,
                   evidence_reference=evidence_reference)


@dataclass(frozen=True)
class VerificationResult:
    """Normalized outcome of one contract evaluation."""

    contract: str
    contract_version: int
    status: str
    all_satisfied: Optional[bool]
    checks: Tuple[CheckResult, ...] = ()
    unavailable_reason: str = ""
    snapshot_ref: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {"contract": self.contract,
                "contract_version": self.contract_version,
                "status": self.status,
                "all_satisfied": self.all_satisfied,
                "checks": [c.to_dict() for c in self.checks],
                "unavailable_reason": self.unavailable_reason,
                "snapshot_ref": self.snapshot_ref}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "VerificationResult":
        try:
            contract = data["contract"]
            version = data["contract_version"]
            status = data["status"]
            all_satisfied = data["all_satisfied"]
            raw_checks = data["checks"]
        except (KeyError, TypeError) as exc:
            raise ContractError(
                f"verification result is missing keys: {exc}") from exc
        if not isinstance(contract, str) or not contract:
            raise ContractError("verification result needs a contract "
                                "name")
        if type(version) is not int or version != CONTRACT_VERSION:
            raise ContractError(
                f"unsupported contract version {version!r} "
                f"(this reader: {CONTRACT_VERSION})")
        if status not in STATUSES:
            raise ContractError(
                f"status must be one of {STATUSES}, got {status!r}")
        if all_satisfied is not None and not isinstance(
                all_satisfied, bool):
            raise ContractError(
                "all_satisfied must be true/false/null, got "
                f"{all_satisfied!r}")
        if not isinstance(raw_checks, list):
            raise ContractError("checks must be a list")
        checks = tuple(CheckResult.from_dict(c) for c in raw_checks)
        if status == "verified" and all_satisfied != _aggregate(list(checks)):
            raise ContractError(
                "verified result aggregate does not match its checks")
        if status == "unavailable" and all_satisfied is not None:
            raise ContractError(
                "unavailable result must have a null aggregate")
        reason = data.get("unavailable_reason", "")
        if not isinstance(reason, str):
            raise ContractError("unavailable_reason must be a string")
        snapshot_ref = data.get("snapshot_ref", "")
        if not isinstance(snapshot_ref, str):
            raise ContractError("snapshot_ref must be a string")
        return cls(contract=contract, contract_version=version,
                   status=status, all_satisfied=all_satisfied,
                   checks=checks, unavailable_reason=reason,
                   snapshot_ref=snapshot_ref)

    def summary(self) -> Dict[str, int]:
        """Per-outcome check counts for partial-success analysis."""
        counts = {"satisfied": 0, "failed": 0, "inconclusive": 0}
        for check in self.checks:
            if check.satisfied is True:
                counts["satisfied"] += 1
            elif check.satisfied is False:
                counts["failed"] += 1
            else:
                counts["inconclusive"] += 1
        return counts


def _check_depth(value: Any, what: str) -> None:
    """Reject evidence nesting past MAX_EVIDENCE_DEPTH (iterative)."""
    stack = [(value, 0)]
    while stack:
        node, depth = stack.pop()
        if depth > MAX_EVIDENCE_DEPTH:
            raise ContractError(
                f"{what} nests past {MAX_EVIDENCE_DEPTH} levels")
        if isinstance(node, dict):
            stack.extend((v, depth + 1) for v in node.values())
        elif isinstance(node, (list, tuple)):
            stack.extend((v, depth + 1) for v in node)


class _OversizedFile(Exception):
    """An evidence file past MAX_EVIDENCE_BYTES (fail shut)."""


def _load_json_file(path: str) -> Any:
    """Parse a JSON file with size + recursion guards.

    Raises OSError (unreadable), ValueError (malformed),
    RecursionError (nesting bomb), _OversizedFile (too big).
    Callers map these to their own failure mode. The size cap is
    enforced by a bounded read, not stat-then-read (no TOCTOU).
    """
    with open(path, "rb") as fh:
        data = fh.read(MAX_EVIDENCE_BYTES + 1)
    if len(data) > MAX_EVIDENCE_BYTES:
        raise _OversizedFile(
            f"{path!r} exceeds {MAX_EVIDENCE_BYTES} bytes")
    return _json.loads(data.decode("utf-8"))


def read_json_list_file(path: Any, key: str) -> List[Any]:
    """Load ``doc[key]`` from a JSON file; ``[]`` when absent/unreadable.

    Oversized, depth-bomb, or over-nested files raise ContractError
    (a corrupt artifact is loud, never silently empty); anything
    merely absent or malformed yields ``[]`` (missing evidence
    abstains downstream).
    """
    if isinstance(path, Path):
        path = str(path)
    if not isinstance(path, str) or not path:
        return []
    try:
        doc = _load_json_file(path)
    except _OversizedFile as exc:
        raise ContractError(str(exc)) from exc
    except RecursionError as exc:
        raise ContractError(
            f"stages file {path!r} nests too deep to parse") from exc
    except (OSError, ValueError):
        return []
    if not isinstance(doc, dict):
        return []
    _check_depth(doc, f"stages file {path!r}")
    items = doc.get(key)
    return items if isinstance(items, list) else []


def read_stages_file(path: Any) -> List[Dict[str, Any]]:
    """Load a stages file's stage list; ``[]`` when absent/unreadable.

    Canonical loader every adapter delegates to (one implementation,
    one set of guards). Oversized files raise ContractError instead
    of parsing unbounded; anything else unreadable yields ``[]``
    (missing evidence abstains downstream).
    """
    return read_json_list_file(path, "stages")


def stages_path_for_trace(trace_path: Any,
                          suffix: str = STAGES_SUFFIX
                          ) -> Optional[str]:
    """Stages-file path next to a trace/report artifact, if derivable."""
    if not trace_path:
        return None
    stem = trace_path if isinstance(trace_path, str) else str(trace_path)
    if stem.endswith(".replay.json"):
        stem = stem[: -len(".replay.json")]
    elif stem.endswith(".json"):
        stem = stem[: -len(".json")]
    else:
        return None
    return stem + suffix


def stage_states(stages: List[Dict[str, Any]]) -> Dict[str, Dict]:
    """Latest captured state per stage name (canonical; adapters delegate).

    Duplicate stage entries resolve last-wins: captures are an
    append-only time series, so the latest capture is the current
    truth. Non-dict entries and non-dict states are skipped.
    """
    states: Dict[str, Dict] = {}
    for entry in stages:
        if not isinstance(entry, dict) or not isinstance(
                entry.get("state"), dict):
            continue
        name = entry.get("stage")
        if not isinstance(name, str) or not name:
            continue
        states[name] = entry["state"]
    return states


# -- judge input validation (G04 strictness) -------------------------------

def expect_str(expected: Mapping[str, Any], key: str, *,
               contract: str = "?", allow_empty: bool = False) -> str:
    """Required harness string. Anything else is a wiring bug."""
    value = expected.get(key)
    if not isinstance(value, str) or (not value and not allow_empty):
        raise ContractError(
            f"contract {contract!r}: expected[{key!r}] must be a "
            f"{'string' if allow_empty else 'non-empty string'}, "
            f"got {value!r}")
    return value


def expect_int(expected: Mapping[str, Any], key: str, *,
               contract: str = "?", minimum: Optional[int] = None,
               default: Any = None) -> int:
    """Required harness integer (bool is NOT an integer here).

    Missing keys fall back to ``default`` when it is a genuine int;
    otherwise a missing or mistyped key raises ContractError.
    """
    value = expected.get(key, default)
    if type(value) is not int:
        raise ContractError(
            f"contract {contract!r}: expected[{key!r}] must be an "
            f"integer, got {value!r}")
    if minimum is not None and value < minimum:
        raise ContractError(
            f"contract {contract!r}: expected[{key!r}] must be >= "
            f"{minimum}, got {value}")
    return value


def expect_list_str(expected: Mapping[str, Any], key: str, *,
                    contract: str = "?") -> List[str]:
    """Required harness string list. No silent coercion: a string is
    not a one-list (list("ab") == ["a", "b"] would misjudge), and a
    missing key is a wiring bug, not an empty expectation."""
    value = expected.get(key)
    if not isinstance(value, list) or not all(
            isinstance(v, str) for v in value):
        raise ContractError(
            f"contract {contract!r}: expected[{key!r}] must be a "
            f"list of strings, got {value!r}")
    return list(value)


def expect_enum(expected: Mapping[str, Any], key: str,
                allowed: Tuple[str, ...], *,
                contract: str = "?", default: Optional[str] = None
                ) -> str:
    """Required harness enum (with an optional default for omission).

    A provided-but-unknown value is a wiring bug (ContractError),
    never silently treated as another mode.
    """
    value = expected.get(key, default)
    if value not in allowed:
        raise ContractError(
            f"contract {contract!r}: expected[{key!r}] must be one "
            f"of {allowed}, got {value!r}")
    return value


def ev_int(source: Mapping[str, Any], key: str) -> Optional[int]:
    """Strict evidence integer: int (never bool), else None.

    Digit strings decode (hand-made artifacts); anything else —
    including bool, float, null — is not an integer and yields None
    (the check then fails or abstains, never crashes).
    """
    if not isinstance(source, dict):
        return None
    value = source.get(key)
    if type(value) is int:
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def ev_list(source: Mapping[str, Any], key: str) -> List[Any]:
    """Evidence list, or [] unless it is one (never crashes)."""
    if not isinstance(source, dict):
        return []
    value = source.get(key)
    return value if isinstance(value, list) else []


def ev_dict(source: Mapping[str, Any], key: str) -> Dict[str, Any]:
    """Evidence object, or {} unless it is one (never crashes)."""
    if not isinstance(source, dict):
        return {}
    value = source.get(key)
    return value if isinstance(value, dict) else {}


def derive_verdict(status: str, all_satisfied: Optional[bool]) -> str:
    """Map a normalized outcome to the row verdict (single rule).

    ``verified`` + all True -> verified-success; ``verified`` + any
    False -> verified-failure; anything else (unavailable status, or
    an inconclusive aggregate with undecided checks and no failure)
    -> insufficient-evidence. Contradictions cannot arise: the
    aggregate is computed from the checks, never trusted from input.
    """
    if status == "verified" and all_satisfied is True:
        return "verified-success"
    if status == "verified" and all_satisfied is False:
        return "verified-failure"
    return "insufficient-evidence"


def _aggregate(checks: List[CheckResult]) -> Optional[bool]:
    """True when every check holds, False on any failure.

    ``None`` (inconclusive) when there are no checks or when some
    check is undecided and none failed: missing or undecidable
    evidence must never silently count as success — or failure.
    """
    if not checks:
        return None
    if any(c.satisfied is False for c in checks):
        return False
    if any(c.satisfied is None for c in checks):
        return None
    return True


JudgeFn = Callable[[Optional[Dict[str, Any]], List[Dict[str, Any]],
                    Mapping[str, Any]], Dict[str, Any]]
StagesFn = Callable[[Any], List[Dict[str, Any]]]


@dataclass(frozen=True)
class _Entry:
    judge: JudgeFn
    load_stages: StagesFn


_REGISTRY: Dict[str, _Entry] = {}


def register_contract(name: str, judge: JudgeFn,
                      load_stages: StagesFn) -> None:
    """Bind a contract name to its judge and stages loader.

    Re-registering the identical binding is a no-op (keeps
    ``default_registry`` idempotent); rebinding a name to different
    functions raises instead of silently winning.
    """
    if not name or not callable(judge) or not callable(load_stages):
        raise ContractError(f"invalid registration for {name!r}")
    prior = _REGISTRY.get(name)
    if prior is not None and (prior.judge is not judge
                              or prior.load_stages is not load_stages):
        raise ContractError(
            f"contract {name!r} is already registered to different "
            "functions")
    _REGISTRY[name] = _Entry(judge=judge, load_stages=load_stages)


def registered_contracts() -> Tuple[str, ...]:
    """Names currently bound, in registration order."""
    return tuple(_REGISTRY)


def get_contract(name: Any) -> Optional[_Entry]:
    """The registry entry for ``name``, or ``None`` when unknown."""
    return _REGISTRY.get(name) if isinstance(name, str) else None


def default_registry() -> Tuple[str, ...]:
    """Register every adapter judge. Idempotent; returns the names."""
    from adapters import amazon as amazon_adapter
    from adapters import arxiv as arxiv_adapter
    from adapters import bbc as bbc_adapter
    from adapters import crates as crates_adapter
    from adapters import flipkart as flipkart_adapter
    from adapters import github as github_adapter
    from adapters import github_search as gsearch_adapter
    from adapters import pypi as pypi_adapter
    from adapters import saucedemo as sauce_adapter
    from adapters import steam as steam_adapter
    from adapters import stackoverflow as so_adapter
    from adapters import weather as weather_adapter
    from adapters import wikipedia as wiki_adapter
    from adapters import wiktionary as wikt_adapter
    from workbench import studio as studio_module

    for name, judge, loader in (
        ("sauce", sauce_adapter.verify_sauce_order,
         sauce_adapter.stages_for_trace),
        ("sauce-stress", sauce_adapter.verify_stress_order,
         sauce_adapter.stages_for_trace),
        ("flipkart", flipkart_adapter.verify_flipkart_cart,
         flipkart_adapter.stages_for_trace),
        ("wiki", wiki_adapter.verify_wikipedia_lookup,
         wiki_adapter.stages_for_trace),
        ("wikt", wikt_adapter.verify_wiktionary_lookup,
         wikt_adapter.stages_for_trace),
        ("pypi", pypi_adapter.verify_pypi_lookup,
         pypi_adapter.stages_for_trace),
        ("bbc", bbc_adapter.verify_bbc_headlines,
         bbc_adapter.stages_for_trace),
        ("github", github_adapter.verify_github_profile,
         github_adapter.stages_for_trace),
        ("crates", crates_adapter.verify_crates_lookup,
         crates_adapter.stages_for_trace),
        ("weather", weather_adapter.verify_bbc_weather,
         weather_adapter.stages_for_trace),
        ("gsearch", gsearch_adapter.verify_github_search,
         gsearch_adapter.stages_for_trace),
        ("steam", steam_adapter.verify_steam_price,
         steam_adapter.stages_for_trace),
        ("arxiv", arxiv_adapter.verify_arxiv_search,
         arxiv_adapter.stages_for_trace),
        ("so", so_adapter.verify_so_search,
         so_adapter.stages_for_trace),
        ("amazon", amazon_adapter.verify_amazon_price,
         amazon_adapter.stages_for_trace),
        ("studio", studio_module.verify_studio_run,
         studio_module.steps_for_trace),
    ):
        register_contract(name, judge, loader)
    return registered_contracts()


def _unavailable(contract: str, reason: str, snapshot_ref: str
                 ) -> VerificationResult:
    return VerificationResult(
        contract=contract, contract_version=CONTRACT_VERSION,
        status="unavailable", all_satisfied=None, checks=(),
        unavailable_reason=reason, snapshot_ref=snapshot_ref)


def _parse_ts(value: Any) -> Optional[float]:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return datetime.fromisoformat(
            value.strip().replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def judge_contract(
    name: str,
    snapshot: Optional[Dict[str, Any]],
    stages: Any,
    expected: Any,
    *,
    run_id: Optional[str] = None,
    snapshot_ref: str = "",
    run_started: Optional[str] = None,
) -> VerificationResult:
    """Run one registered judge with guards and output validation.

    ``run_id`` binds the snapshot to its run: a snapshot naming a
    different run is evidence for somebody else's episode, so the
    evaluation is ``unavailable`` rather than a verdict. ``run_started``
    (ISO timestamp, when the caller knows it) rejects stale snapshots
    captured before the run began. Malformed judge output — or a
    judge that crashes on hostile evidence — raises
    :class:`ContractError` — a judge bug must never become a quiet
    misjudgment.
    """
    entry = get_contract(name)
    if entry is None:
        raise ContractError(f"unknown verification contract {name!r}")
    if snapshot is not None and not isinstance(snapshot, dict):
        raise ContractError(
            f"contract {name!r}: snapshot must be an object or null")
    if not isinstance(stages, list):
        raise ContractError(
            f"contract {name!r}: stages must be a list")
    if not isinstance(expected, Mapping):
        raise ContractError(
            f"contract {name!r}: expected must be a mapping")
    _check_depth(snapshot, f"contract {name!r} snapshot")
    _check_depth(stages, f"contract {name!r} stages")
    _check_depth(expected, f"contract {name!r} expected")
    if snapshot is None and not stages:
        return _unavailable(name, "no snapshot and no stage evidence",
                            snapshot_ref)
    if (run_id is not None and snapshot is not None
            and snapshot.get("run_id") != run_id):
        return _unavailable(
            name,
            f"snapshot belongs to run {snapshot.get('run_id')!r}, "
            f"expected run {run_id!r}",
            snapshot_ref)
    if run_started is not None and snapshot is not None:
        captured = _parse_ts(snapshot.get("captured_at"))
        started = _parse_ts(run_started)
        if (captured is not None and started is not None
                and captured < started - 5):
            return _unavailable(
                name,
                f"snapshot captured at {snapshot.get('captured_at')!r}, "
                f"before run start {run_started!r}: stale evidence",
                snapshot_ref)
    try:
        raw = entry.judge(snapshot, stages, expected)
    except ContractError:
        raise
    except Exception as exc:  # noqa: BLE001 — fail closed, loudly
        raise ContractError(
            f"contract {name!r}: judge crashed instead of judging: "
            f"{type(exc).__name__}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ContractError(
            f"contract {name!r}: judge must return a mapping, got "
            f"{type(raw).__name__}")
    status = raw.get("status")
    if status not in STATUSES:
        raise ContractError(
            f"contract {name!r}: status must be one of {STATUSES}, "
            f"got {status!r}")
    raw_checks = raw.get("checks")
    if not isinstance(raw_checks, list):
        raise ContractError(
            f"contract {name!r}: checks must be a list")
    try:
        checks = [CheckResult.from_dict(c) for c in raw_checks]
    except ContractError as exc:
        raise ContractError(f"contract {name!r}: {exc}") from exc
    if status == "unavailable":
        reason = raw.get("unavailable_reason", "")
        if not isinstance(reason, str):
            raise ContractError(
                f"contract {name!r}: unavailable_reason must be a "
                "string")
        return VerificationResult(
            contract=name, contract_version=CONTRACT_VERSION,
            status=status, all_satisfied=None,
            checks=tuple(checks), unavailable_reason=reason,
            snapshot_ref=snapshot_ref)
    return VerificationResult(
        contract=name, contract_version=CONTRACT_VERSION,
        status=status, all_satisfied=_aggregate(checks),
        checks=tuple(checks), snapshot_ref=snapshot_ref)


def replay_from_disk(
    name: str,
    snapshot_path: Any,
    stages: Any,
    expected: Any,
    *,
    run_id: Optional[str] = None,
) -> VerificationResult:
    """Re-run a judge from a stored snapshot file (offline replay).

    The snapshot is loaded, minimally validated, and fed to
    :func:`judge_contract` — the same code path as live evaluation.
    Unreadable or malformed artifacts yield ``unavailable`` with the
    reason, never a verdict and never an exception — including for
    unknown contracts, bad stages/expected shapes, and judge bugs
    (a judge bug during replay is recorded in the reason; live
    judging still raises it loudly via :func:`judge_contract`).
    """
    try:
        snapshot_ref = str(snapshot_path)
    except Exception:  # noqa: BLE001 — pathological input
        snapshot_ref = "<unprintable>"
    try:
        snapshot = _load_json_file(str(snapshot_path))
    except _OversizedFile as exc:
        return _unavailable(name, f"snapshot oversized: {exc}",
                            snapshot_ref)
    except RecursionError as exc:
        return _unavailable(name, f"snapshot is not JSON: {exc}",
                            snapshot_ref)
    except (OSError, TypeError, ValueError) as exc:
        # ValueError covers NUL paths and undecodable bytes
        # (UnicodeDecodeError); every read failure is unavailable.
        return _unavailable(name, f"snapshot unreadable: {exc}",
                            snapshot_ref)
    if not isinstance(snapshot, dict):
        return _unavailable(name, "snapshot is not a JSON object",
                            snapshot_ref)
    if not isinstance(name, str) or get_contract(name) is None:
        return _unavailable(name if isinstance(name, str) else "?",
                            f"unknown verification contract {name!r}",
                            snapshot_ref)
    try:
        return judge_contract(name, snapshot, stages, expected,
                              run_id=run_id, snapshot_ref=snapshot_ref)
    except Exception as exc:  # noqa: BLE001 — replay never raises
        return _unavailable(name, f"judge failed during replay: {exc}",
                            snapshot_ref)


__all__ = [
    "CONTRACT_VERSION",
    "MAX_EVIDENCE_BYTES",
    "MAX_EVIDENCE_DEPTH",
    "STAGES_SUFFIX",
    "STATUSES",
    "CheckResult",
    "ContractError",
    "JudgeFn",
    "StagesFn",
    "VerificationResult",
    "default_registry",
    "derive_verdict",
    "ev_dict",
    "ev_int",
    "ev_list",
    "expect_enum",
    "expect_int",
    "expect_list_str",
    "expect_str",
    "get_contract",
    "judge_contract",
    "read_json_list_file",
    "read_stages_file",
    "register_contract",
    "registered_contracts",
    "replay_from_disk",
    "stage_states",
    "stages_path_for_trace",
]
