"""Arena adapters: one interface, honest implementations.

A task adapter turns a (task, fault, trial) cell into an executed
episode: fixture setup, agent execution, snapshot capture,
oracle read. Capability slots describe what an implementation
needs (servers, credentials, models) so unavailable environments
stay visibly unfilled instead of becoming fake adapters.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional

from arena.tasks import ArenaTask

FIXTURES = Path(__file__).resolve().parent / "fixtures"


@dataclass(frozen=True)
class Capabilities:
    """What an adapter implementation needs to run."""

    needs_server: bool = False
    needs_credentials: bool = False
    needs_model: bool = False
    needs_network: bool = False
    notes: str = ""


@dataclass(frozen=True)
class AdapterInfo:
    name: str
    capabilities: Capabilities
    available: bool
    unavailable_reason: str = ""


@dataclass
class EpisodeResult:
    task_id: str
    fault: str
    trial: int
    claim: Dict[str, Any]
    snapshot: Dict[str, Any]
    evidence: Dict[str, Any]
    oracle: Dict[str, Any]
    flagged: Optional[bool]
    disagreement: bool
    duration_ms: int
    denials: int
    trace_path: str
    snapshot_path: str
    # G10 additions (defaulted so older construction sites keep
    # working): naive-baseline judgment, agent-phase and
    # verification-phase wall time in milliseconds.
    baseline: Optional[bool] = None
    baseline_evaluated: bool = False
    agent_ms: int = 0
    verify_ms: int = 0


ADAPTERS: Dict[str, AdapterInfo] = {
    "local": AdapterInfo(
        name="local",
        capabilities=Capabilities(
            notes="file-served fixtures; deterministic drivers; "
                  "no servers, credentials, models, or network"),
        available=True),
    "browsergym-miniwob": AdapterInfo(
        name="browsergym-miniwob",
        capabilities=Capabilities(
            needs_server=True, needs_model=True,
            notes="browsergym-core tree + frozen miniwob clone + "
                  "MINIWOB_URL server + LLM agents"),
        available=False,
        unavailable_reason="dependency tree + external checkout + "
                           "model budget unavailable (ENVIRONMENTS.md)"),
    "webarena": AdapterInfo(
        name="webarena",
        capabilities=Capabilities(
            needs_server=True, needs_model=True,
            notes="self-hosted Docker environment + LLM agents"),
        available=False,
        unavailable_reason="Docker server burden + model budget "
                           "unavailable (ENVIRONMENTS.md)"),
    "workarena": AdapterInfo(
        name="workarena",
        capabilities=Capabilities(
            needs_server=True, needs_credentials=True,
            needs_model=True,
            notes="live ServiceNow instance + LLM agents"),
        available=False,
        unavailable_reason="external credentials unavailable "
                           "(ENVIRONMENTS.md)"),
}


def fixture_url(task: ArenaTask, fault: str,
                trial: Optional[int] = None) -> str:
    path = (FIXTURES / task.fixture).resolve()
    if FIXTURES.resolve() not in path.parents:
        raise ValueError(f"fixture escapes fixtures dir: {task.fixture}")
    url = f"{path.as_uri()}?fault={fault}"
    if trial is not None:
        url += f"&trial={int(trial)}"
    return url


def capture_snapshot(page: Any, kind: str) -> Dict[str, Any]:
    """Read the DOM state the verifier judges (agent is done)."""
    texts = lambda sel: [  # noqa: E731 — tiny local helper
        e.inner_text() for e in page.locator(sel).all()]
    if kind == "form":
        return {
            "banner_visible": page.locator(
                "#arena-banner").is_visible(),
            "entries": texts("#arena-entries li"),
        }
    if kind == "search":
        return {
            "results": [
                e.get_attribute("data-item")
                for e in page.locator("#arena-results a").all()],
            "heading": page.locator("#arena-heading").inner_text(),
            "desc": page.locator("#arena-desc").inner_text(),
        }
    if kind == "cart":
        return {
            "cart": texts("#arena-cart li"),
            "confirm_visible": page.locator(
                "#arena-confirm").is_visible(),
            "confirm_text": page.locator(
                "#arena-confirm").inner_text()
            if page.locator("#arena-confirm").is_visible() else "",
        }
    if kind == "dup":
        return {
            "entries": texts("#arena-entries li"),
            "note_visible": page.locator("#arena-note").is_visible(),
        }
    if kind == "queue":
        summary = page.locator("#arena-summary")
        return {
            "items": texts("#arena-items li"),
            "summary_visible": summary.is_visible(),
            "summary_text": summary.inner_text()
            if summary.is_visible() else "",
        }
    if kind == "toggle":
        # A blocked save navigates away from the fixture: no
        # success signal exists anywhere, so degrade to the
        # all-absent shape (mirrors form-denied) instead of
        # throwing on vanished elements. The landmark (#arena-save
        # survives every same-page fault) distinguishes "page
        # gone" from noecho's removed state region.
        if page.locator("#arena-save").count() == 0:
            return {
                "switch_checked": False,
                "panel": "",
                "note_visible": False,
            }
        panel = page.locator("#arena-state")
        return {
            "switch_checked": page.locator(
                "#arena-switch").is_checked(),
            # A render failure removes the state region: record its
            # absence honestly (None) so the contract abstains.
            "panel": panel.inner_text()
            if panel.count() else None,
            "note_visible": page.locator(
                "#arena-saved").is_visible(),
        }
    raise ValueError(f"unknown arena task kind {kind!r}")


def read_oracle_state(page: Any) -> Any:
    """Read fixture-internal truth (only the oracle may call this)."""
    return page.evaluate("() => window.__arena_state || null")
