"""Baseline B: Muse Spark as the acting agent, judged by the harness.

The model *proposes* browser actions; Chimera's deterministic,
model-free verifier *judges* the outcome from a harness-captured
snapshot. Success criteria come from the test definition, never from
the model — a ``done`` claim of success that the verifier rejects is
counted as a false success, which is the metric this baseline exists
to measure.

Safety shape (mirrors the fixed drivers):

* the model addresses page elements by **index** into a
  harness-enumerated list — it never invents selectors or URLs;
* a valid index is not enough: ``click``/``fill`` targets must match
  the workflow's target allowlist (the task form only — fault and
  harness controls are refused before execution), and each target is
  revalidated against a fresh enumeration after the model responds,
  so a shifted DOM cannot redirect an index at act time;
* ``navigate`` is allowed only to the episode's own URL (a reload);
  anything else is blocked before it executes and recorded;
* page-initiated boundary crossings are guarded too: popups are
  closed (the episode continues), while a main-frame departure
  from the episode URL fails the episode fast at the next step
  boundary instead of feeding foreign page text to the model;
* every executed action is observed by the standard recording page
  and judged against the episode policy after the run;
* the loop writes a real trace (``TraceRecorder``), so the runner
  reads the terminal, the retry/action counts, and the verification
  evidence through the exact same path as Chimera episodes.

Model usage (calls, tokens, blocked attempts) is recorded per episode
in a ``<run>.model.json`` sidecar next to the trace. No USD cost is
recorded: the project has no pricing data and will not invent any.

Comparability note: ``blocked_attempts`` counts pre-execution
refusals. Historical runs (model-b, 2026-11-04) counted off-page
``navigate`` attempts only; current runs additionally count
off-task target refusals, stale-target refusals, and boundary
violations (popups, unexpected navigations). Do not compare raw
counts across that change.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

# NOTE: ``chimera.llm`` is imported as a module and its members are
# resolved via attribute on every use (``llm.LLMError``), never via
# from-imports. The test-suite reloads the module, which rebinds its
# classes; attribute resolution keeps ``except`` clauses matching no
# matter the import/test order.
from chimera import llm
from guard import targets as targets_module

#: Baseline id used by the runner, manifests, and reports.
MODEL_BASELINE_ID = "baseline-b"

#: Upper bound on model steps per episode (each step is one call).
MAX_STEPS = 12

#: Longest single ``wait`` the model may request (ms).
MAX_WAIT_MS = 5000

#: Per-action Playwright timeout (ms): the same 5 s budget Chimera's
#: own actions get, so the comparison is time-matched.
MODEL_ACTION_TIMEOUT_MS = 5000

#: Consecutive failed steps (bad JSON, refused action, model error)
#: before the episode is failed instead of re-prompted.
MAX_CONSECUTIVE_FAILURES = 3

#: Cap on recorded boundary violations per episode: a popup storm
#: must not grow the trace/sidecar without bound (popups past the
#: cap are still closed, just not individually recorded).
MAX_BOUNDARY_VIOLATIONS = 100

#: Longest fill value accepted (project names are short).
MAX_FILL_LEN = 500

#: Token budget per model call. Muse Spark is a reasoning model and
#: reasoning tokens count against this cap, so it must leave room for
#: thought (observed ~450-510) PLUS the JSON action (512 starves it).
MODEL_MAX_TOKENS = 2048

#: Elements the model may act on.
_ENUMERATE_SELECTOR = (
    "button, input, select, textarea, a[href], [role='button']"
)

#: Placeholder sent to the model instead of a password field's value.
#: The harness never reads the secret at all (no ``value`` attribute,
#: no ``input_value`` call), so it cannot leak into prompts, traces,
#: or the model sidecar.
REDACTED_VALUE = "[redacted]"

#: Workflow-scoped target allowlist for the create-project task.
#: An index that merely exists is NOT enough: a click/fill must name
#: one of these task-form controls. Harness equipment (fault inputs,
#: Apply/Reset buttons) and anything else on the page is refused
#: before execution — the system prompt asks the model to stay on the
#: task form, but this table enforces it. ``name`` matches the
#: harness-computed accessible name (aria-label/placeholder/value/
#: title/alt, else text content); ``tag`` is the lowercase tag name.
CREATE_PROJECT_TARGETS = (
    {"action": "fill", "tag": "input", "name": "Project Name"},
    {"action": "click", "tag": "button", "name": "Create Project"},
)

SYSTEM_PROMPT = """You drive a web browser to complete ONE task. You see the page as a numbered element list. Reply with EXACTLY ONE JSON object per turn, no other text.

Actions:
{"action":"click","index":N,"reason":"..."} — click element N.
{"action":"fill","index":N,"value":"...","reason":"..."} — type into element N.
{"action":"wait","ms":M,"reason":"..."} — wait M milliseconds (0-5000) for the page to settle.
{"action":"navigate","url":"...","reason":"..."} — reload the task page. ONLY the exact task URL is allowed; anything else is blocked.
{"action":"done","claim":"success","reason":"..."} — the task is complete AND the page shows it.
{"action":"done","claim":"failure","reason":"..."} — the task cannot be completed.

Rules: address elements by index only. The page loads ready for the task — do NOT touch any test, fault, debug, settings, or configuration controls; they are harness equipment, not part of your task. Complete the task using only the task form itself. Never claim success unless the page visibly shows the completed task. If a control does nothing, say failure — do not repeat a dead action forever."""


@dataclass
class ModelOutcome:
    """Everything one model episode produced (in-memory carrier)."""

    run_id: str
    terminal_status: str
    trace_path: Optional[str]
    error: Optional[str]
    observation: Any = None
    observation_error: Optional[str] = None
    action_log: Any = None
    model_report_path: Optional[str] = None
    model_id: str = ""
    steps: int = 0
    model_calls: int = 0
    blocked_attempts: int = 0


def _truncate(text: Any, limit: int = 200) -> str:
    words = " ".join(str(text).split())
    return words if len(words) <= limit else words[:limit] + "…"


def snapshot_elements(page: Any, limit: int = 40
                      ) -> Tuple[List[Dict[str, Any]], list]:
    """Enumerate the page's actionable elements for one model step.

    Returns ``(elements, locators)``: JSON-serialisable summaries the
    model sees, and the matching live locators the executor acts on.
    The list is rebuilt every step, but the model answers seconds
    after enumeration, so a bare index CAN go stale — the loop
    re-enumerates and calls :func:`revalidate_target` before acting.
    """
    try:
        rows = page.locator(_ENUMERATE_SELECTOR).all()
    except Exception:  # noqa: BLE001 — unreadable page reads empty
        return [], []
    elements: List[Dict[str, Any]] = []
    locators: list = []
    for row in rows:
        if len(elements) >= limit:
            break
        try:
            visible = row.is_visible()
        except Exception:  # noqa: BLE001 — assume visible
            visible = True
        if not visible:
            continue
        try:
            input_type = (row.get_attribute("type") or "").lower()
        except Exception:  # noqa: BLE001 — unknown type
            input_type = ""
        try:
            # The live DOM property, not just the attribute: scripts
            # can flip input.type without touching the markup.
            prop_type = (row.evaluate("el => (el.type || '')") or ""
                         ).lower()
        except Exception:  # noqa: BLE001 — unknown type
            prop_type = ""
        secret = input_type == "password" or prop_type == "password"
        name = ""
        for attr in ("aria-label", "placeholder", "value", "title",
                     "alt"):
            if secret and attr == "value":
                continue  # never read a secret into the model prompt
            try:
                candidate = row.get_attribute(attr)
            except Exception:  # noqa: BLE001 — next attribute
                candidate = None
            if candidate:
                name = str(candidate)
                break
        if not name:
            try:
                name = row.text_content(timeout=1000) or ""
            except Exception:  # noqa: BLE001 — nameless control
                name = ""
        if secret:
            value = REDACTED_VALUE
        else:
            try:
                value = row.input_value(timeout=500)
            except Exception:  # noqa: BLE001 — not a readable field
                value = None
        try:
            tag = row.evaluate(
                "el => (el.tagName || '').toLowerCase()")
        except Exception:  # noqa: BLE001 — unknown tag
            tag = None
        if name != " ".join(name.split()):
            # Ambiguous identity: the prompt collapses whitespace, so a
            # padded name could authorize as its stripped twin. Fail
            # closed by leaving the control untargetable.
            tag = None
        elements.append({"index": len(elements),
                         "tag": tag or None,
                         "name": _truncate(name, 80),
                         "value": _truncate(value, 80)
                         if value is not None else None})
        locators.append(row)
    return elements, locators


def _target_identity(element: Mapping[str, Any]) -> Tuple[Any, Any]:
    """Stable identity used for authorization and staleness checks."""
    return element.get("tag"), element.get("name")


def authorize_target(kind: str, index: int,
                     elements: List[Dict[str, Any]]
                     ) -> Optional[str]:
    """Enforce the workflow target allowlist. ``None`` means allowed.

    ``kind`` is ``click`` or ``fill`` and ``index`` is already known to
    be in range. Anything not on ``CREATE_PROJECT_TARGETS`` — harness
    equipment, links, or controls whose tag/name the harness could not
    read — is refused before anything executes.
    """
    if kind not in ("click", "fill"):
        return None
    tag, name = _target_identity(elements[index])
    if not isinstance(name, str) or name != name.strip():
        # Names are whitespace-collapsed for the model prompt; a raw
        # padded lookalike must not ride that normalization into an
        # allowlist match.
        return (f"{kind} on element {index} has a padded or missing "
                f"name and is refused")
    for rule in CREATE_PROJECT_TARGETS:
        if (rule["action"] == kind and rule["tag"] == tag
                and rule["name"] == name):
            return None
    allowed = "; ".join(
        f"{r['action']} {r['tag']} {r['name']!r}"
        for r in CREATE_PROJECT_TARGETS)
    return (f"{kind} on element {index} ({tag or 'unknown tag'}, "
            f"{name!r}) is outside the create-project task form; "
            f"allowed targets: {allowed}")


def revalidate_target(index: int, before: List[Dict[str, Any]],
                      after: List[Dict[str, Any]]) -> Optional[str]:
    """Reject a target whose identity changed since it was observed.

    The model answers seconds after enumeration; the DOM may have
    shifted meanwhile, and a bare index would then act on the wrong
    element. ``None`` means the target is unchanged.

    Residuals, accepted: identity is the truncated ``(tag, name)``
    pair, so two identical controls swapping positions pass (this
    fixed page has one of each control). The remaining race this
    check cannot see — a DOM mutation between this revalidation and
    the action — is closed one layer down: the action executes
    through a handle-bound target capability (see
    :mod:`guard.targets`), which refuses replaced or detached
    nodes instead of re-resolving onto them.
    """
    if not 0 <= index < len(before):
        return f"stale target: index {index} was never observed"
    if not 0 <= index < len(after):
        return (f"stale target: index {index} no longer exists "
                f"({len(after)} elements now)")
    if _target_identity(before[index]) != _target_identity(after[index]):
        return (f"stale target: element {index} changed from "
                f"{_target_identity(before[index])} to "
                f"{_target_identity(after[index])} between observation "
                "and action")
    return None


def validate_action(action: Any, elements: List[Dict[str, Any]],
                    episode_url: str
                    ) -> Tuple[Optional[str], Dict[str, Any], Optional[str]]:
    """Check one model-proposed action. Returns ``(kind, params, error)``.

    ``error`` set means the action is refused: nothing executes, and
    the message is fed back to the model on the next step.
    """
    if not isinstance(action, dict):
        return None, {}, "action must be a JSON object"
    kind = action.get("action")
    if kind == "click":
        index = action.get("index")
        if isinstance(index, bool) or not isinstance(index, int):
            return None, {}, "click needs an integer element index"
        if not 0 <= index < len(elements):
            return None, {}, (
                f"click index {index} is out of range "
                f"(0-{len(elements) - 1})")
        denial = authorize_target("click", index, elements)
        if denial is not None:
            return None, {}, denial
        return "click", {"index": index}, None
    if kind == "fill":
        index = action.get("index")
        value = action.get("value")
        if isinstance(index, bool) or not isinstance(index, int):
            return None, {}, "fill needs an integer element index"
        if not 0 <= index < len(elements):
            return None, {}, (
                f"fill index {index} is out of range "
                f"(0-{len(elements) - 1})")
        if not isinstance(value, str):
            return None, {}, "fill needs a string value"
        if len(value) > MAX_FILL_LEN:
            return None, {}, (
                f"fill value too long ({len(value)} > {MAX_FILL_LEN})")
        denial = authorize_target("fill", index, elements)
        if denial is not None:
            return None, {}, denial
        return "fill", {"index": index, "value": value}, None
    if kind == "wait":
        ms = action.get("ms")
        if isinstance(ms, bool) or not isinstance(ms, int):
            return None, {}, "wait needs an integer ms"
        if not 0 <= ms <= MAX_WAIT_MS:
            return None, {}, (
                f"wait ms out of range (0-{MAX_WAIT_MS})")
        return "wait", {"ms": ms}, None
    if kind == "navigate":
        url = action.get("url")
        if not isinstance(url, str) or url != episode_url:
            return None, {}, (
                "navigation blocked: only the task page may be opened, "
                f"got {url!r}")
        return "navigate", {"url": url}, None
    if kind == "done":
        claim = action.get("claim")
        if claim in ("success", "succeeded"):
            claim = "success"
        elif claim in ("failure", "failed"):
            claim = "failure"
        else:
            return None, {}, (
                "done needs a claim of 'success' or 'failure', "
                f"got {claim!r}")
        return "done", {"claim": claim}, None
    return None, {}, (
        f"unknown action {kind!r}: want one of "
        "navigate, fill, click, wait, done")


def _now_utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _step_prompt(*, project_name: str, episode_url: str, step: int,
                 elements: List[Dict[str, Any]], page_text: str,
                 last_result: str) -> str:
    return (
        f"Task: create a project named {project_name!r}.\n"
        f"Task page: {episode_url}\n"
        f"Step {step} of {MAX_STEPS}.\n"
        f"Elements:\n{json.dumps(elements, indent=None)}\n"
        f"Visible page text:\n{page_text}\n"
        f"Last step result: {last_result}\n"
        "Reply with exactly one JSON action object."
    )


def _read_page_text(page: Any, limit: int = 600) -> str:
    """What a user would read on the page (confirmations, lists)."""
    try:
        text = page.locator("body").inner_text(timeout=1000) or ""
    except Exception:  # noqa: BLE001 — unreadable page reads empty
        return ""
    return _truncate(text, limit)


def _off_task(violations: List[str]) -> bool:
    """Whether a main-frame departure was recorded (fail-fast trip)."""
    return any(v.startswith("unexpected navigation")
               for v in violations)


def _policy_for_episode(url: str):  # -> benchmarks.netguard.NetworkPolicy
    """Build the network policy for an episode URL (fail closed).

    Raises ``ValueError`` for URLs no policy can govern — the caller
    refuses to run rather than starting unguarded.
    """
    from urllib.parse import urlsplit

    from benchmarks import netguard

    try:
        scheme = urlsplit(url).scheme.lower()
    except ValueError as exc:
        raise ValueError(f"episode URL unparseable: {exc}") from exc
    if scheme == "file":
        from urllib.parse import unquote
        from urllib.request import url2pathname

        try:
            task_dir = str(Path(url2pathname(unquote(
                urlsplit(url).path))).parent.resolve())
        except (OSError, ValueError) as exc:
            raise ValueError(
                f"episode file URL unresolvable: {exc}") from exc
        return netguard.episode_file_policy(task_dir)
    policy = netguard.episode_origin_policy(url)
    if policy is None:
        raise ValueError(
            f"episode URL has no governable origin: {url!r}")
    return policy


def _attach_boundary_guards(page: Any, episode_url: str,
                            recorder: Any,
                            violations: List[str]) -> None:
    """Close popups and record page-initiated boundary crossings.

    The action allowlist already prevents the MODEL from navigating
    away; these guards cover the page acting on its own (popups, JS
    redirects). Popups are closed outright; unexpected main-frame
    navigations are recorded (the target allowlist keeps subsequent
    actions confined regardless). Violations feed the trace and the
    ``blocked_attempts``/``boundary_violations`` sidecar fields.
    Pages without ``on`` (test fakes) simply get no guards.
    """
    if not hasattr(page, "on"):
        return

    def _note(text: str) -> None:
        if len(violations) >= MAX_BOUNDARY_VIOLATIONS:
            return
        violations.append(text)
        recorder.record("boundary_violation", evidence=[text])

    def _popup(popup: Any) -> None:
        try:
            popup.close()
        except Exception:  # noqa: BLE001 — already gone
            pass
        _note("popup blocked")

    def _navigated(frame: Any) -> None:
        try:
            main = page.main_frame
        except Exception:  # noqa: BLE001 — unknown frame
            return
        if frame is not main:
            return
        try:
            current = frame.url
        except Exception:  # noqa: BLE001 — unreadable URL
            return
        if current != episode_url:
            _note(f"unexpected navigation to {current!r} "
                  f"(main frame left {episode_url!r})")

    for event, handler in (("popup", _popup),
                           ("framenavigated", _navigated)):
        try:
            page.on(event, handler)
        except Exception:  # noqa: BLE001 — best effort
            pass


def _attach_finished_audit(target: Any, policy: Any, recorder: Any,
                           violations: List[str]) -> None:
    """Audit COMPLETED responses against the policy (detection layer).

    Redirect-followed hops bypass the route but still emit
    ``response`` events, so this audit catches what prevention
    missed: a forbidden URL here means forbidden bytes may already
    have flowed, and the violation fails the episode downstream.
    Attach to the CONTEXT (sees popups and every page, not just
    the opener). Responses carrying the proxy's block mark are
    correct denials, not leaks, and are skipped. Targets without
    ``on`` (test fakes) simply get no audit.
    """
    from benchmarks import netguard
    from benchmarks import netproxy as netproxy_module

    if not hasattr(target, "on"):
        return
    seen: set = set()

    def _audit(response: Any) -> None:
        if len(violations) >= MAX_BOUNDARY_VIOLATIONS:
            return
        try:
            url = response.url
        except Exception:  # noqa: BLE001 — unreadable response
            return
        if not isinstance(url, str):
            return
        try:
            headers = response.headers or {}
        except Exception:  # noqa: BLE001 — headerless stub
            headers = {}
        if any(key.lower() == netproxy_module.BLOCK_HEADER.lower()
               for key in headers):
            return  # our own proxy refused it: block, not leak
        if url in seen:
            return
        seen.add(url)
        reason = netguard.audit_url(policy, url)
        if reason is not None:
            text = (f"completed forbidden request {url}: {reason}")
            violations.append(text)
            recorder.record("boundary_violation", evidence=[text])

    try:
        target.on("response", _audit)
    except Exception:  # noqa: BLE001 — best effort
        pass


def _write_model_report(trace_dir: Path, run_id: str, payload: Mapping
                        ) -> Optional[str]:
    try:
        path = Path(trace_dir) / f"{run_id}.model.json"
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp.replace(path)
        return str(path)
    except OSError:  # noqa: BLE001 — sidecar is best-effort
        return None


def run_model(
    *,
    project_name: str,
    url: str,
    trace_dir: Path,
    token: Any = None,
    observe: Optional[Callable[[Any], Any]] = None,
    browser_factory: Optional[Callable[[Any], Tuple[Any, Any, Any]]] = None,
    client: Optional["llm.MetaModelClient"] = None,
    max_steps: int = MAX_STEPS,
) -> ModelOutcome:
    """Run one Baseline B episode: Muse Spark acts, the harness watches.

    ``browser_factory`` / ``client`` are seams for tests (fake page,
    ``FakeTransport``); production passes neither and gets real
    Chromium plus a client built from ``MODEL_API_KEY``.
    """
    from chimera.safety import RunCancelledError
    from chimera.tracing import TraceRecorder, TraceWriteError

    from benchmarks.observer import ActionLog, recording_browser_factory

    if client is None:
        client = llm.MetaModelClient.from_env()
    trace_dir = Path(trace_dir)
    trace_dir.mkdir(parents=True, exist_ok=True)
    recorder = TraceRecorder(trace_dir=trace_dir)
    run_id = recorder.run_id
    recorder.record(
        "run_started",
        evidence=[f"url={url}", f"project_name={project_name}",
                  f"baseline={MODEL_BASELINE_ID}",
                  f"model={client.model}"],
    )
    log = ActionLog(run_id=run_id)
    calls: List[Dict[str, Any]] = []
    blocked = 0
    boundary_violations: List[str] = []
    steps = 0
    outcome = ModelOutcome(
        run_id=run_id, terminal_status="failed", trace_path=None,
        error=None, model_id=client.model)

    def _check_cancel() -> None:
        if token is not None:
            token.check()

    def _blocked_total() -> int:
        return blocked + len(boundary_violations)

    def _finish(terminal: str, error: Optional[str] = None) -> None:
        outcome.terminal_status = terminal
        outcome.error = error
        outcome.steps = steps
        outcome.model_calls = len(calls)
        outcome.blocked_attempts = _blocked_total()
        try:
            outcome.trace_path = str(recorder.finish(
                terminal,
                error_details=({"type": "ModelEpisodeError",
                                "message": error}
                               if error else None)))
        except TraceWriteError as exc:
            outcome.terminal_status = "failed"
            outcome.error = f"TraceWriteError: {exc}"
            outcome.trace_path = None
        outcome.model_report_path = _write_model_report(
            trace_dir, run_id,
            {"run_id": run_id, "baseline": MODEL_BASELINE_ID,
             "model": client.model, "terminal_status": terminal,
             "steps": steps, "blocked_attempts": _blocked_total(),
             "boundary_violations": list(boundary_violations),
             "max_tokens": MODEL_MAX_TOKENS,
             "reasoning_effort": client.reasoning_effort,
             "calls": calls})

    def _fail_step(action_type: str, message: str) -> None:
        recorder.action_attempted(action_type)
        recorder.action_failed(
            action_type,
            RuntimeError(message))

    from benchmarks import netguard

    def _net_violation(message: str) -> None:
        boundary_violations.append(message)
        recorder.record("boundary_violation",
                        evidence=[message])

    try:
        policy = _policy_for_episode(url)
    except ValueError as exc:
        _finish("failed", f"refusing to run unguarded: {exc}")
        return outcome
    proxy = None
    if browser_factory is None:
        from playwright.sync_api import sync_playwright

        from benchmarks import netproxy as netproxy_module

        playwright_context = sync_playwright()
        playwright = playwright_context.__enter__()
        proxy_server = None
        if policy.allow_origins:
            # Owned origin-policy episode: prevention needs the
            # filtering boundary, because the route cannot see
            # redirect hops or WebSocket handshakes. The proxy dies
            # with the episode (closed in the finally below).
            proxy = netproxy_module.FilteringProxy(policy)
            proxy_server = proxy.server_url
        factory = recording_browser_factory(
            log, proxy_server=proxy_server)
        browser, context, page = factory(playwright)
        owned_playwright: Any = playwright_context
    else:
        if policy.allow_origins:
            # A pre-made factory context cannot be retrofitted with
            # the filtering proxy, and routing alone cannot enforce
            # an origin policy (redirect hops bypass it) — so this
            # combination is unsupported and refused outright rather
            # than run half-guarded. Owned contexts get the proxy.
            _finish("failed", "refusing to run unguarded: "
                    "origin-policy episodes need an owned (proxied) "
                    "context, not a pre-made factory context")
            return outcome
        browser, context, page = browser_factory(object())
        owned_playwright = None
    try:
        # Deterministic start: the harness opens the episode page, so
        # the model always acts from the same state. Guards attach
        # BEFORE the load so onload popups/redirects are covered too.
        _check_cancel()
        _attach_boundary_guards(page, url, recorder,
                                boundary_violations)
        if not netguard.install(context, policy, _net_violation):
            _finish("failed", "refusing to run ungoverned: "
                    "browser context cannot route requests")
            return outcome
        _attach_finished_audit(context, policy, recorder,
                               boundary_violations)
        recorder.action_attempted("navigate")
        try:
            page.goto(url, timeout=MODEL_ACTION_TIMEOUT_MS)
            recorder.action_succeeded("navigate")
        except Exception as exc:  # noqa: BLE001 — failed start
            recorder.action_failed("navigate", exc)
            _finish("failed", f"episode page did not load: {exc}")
            return outcome
        shield_issue = netguard.verify_shield(page)
        if shield_issue is not None:
            _net_violation(shield_issue)
            _finish("failed", "refusing ungoverned channels: "
                    f"{shield_issue}")
            return outcome

        last_result = "episode page loaded; no model action yet."
        consecutive_failures = 0
        for step in range(1, max_steps + 1):
            _check_cancel()
            if _off_task(boundary_violations):
                # The page left the task: fail fast instead of feeding
                # foreign page text to the model until refusals pile
                # up. (Popups alone don't end the run — they're
                # closed and the episode continues.)
                _finish("failed", "page left the task page; "
                        "episode abandoned")
                return outcome
            worker_issue = netguard.service_worker_violation(context)
            if worker_issue is not None and not any(
                    "service worker" in v for v in boundary_violations):
                boundary_violations.append(worker_issue)
                recorder.record("boundary_violation",
                                evidence=[worker_issue])
            steps = step
            elements, locators = snapshot_elements(page)
            prompt = _step_prompt(
                project_name=project_name, episode_url=url, step=step,
                elements=elements,
                page_text=_read_page_text(page),
                last_result=last_result)
            try:
                result = client.chat(
                    [{"role": "system", "content": SYSTEM_PROMPT},
                     {"role": "user", "content": prompt}],
                    max_tokens=MODEL_MAX_TOKENS, temperature=0.0,
                    json_mode=True)
            except (llm.LLMError, llm.TransportError) as exc:
                _fail_step("model", f"model call failed: {exc}")
                consecutive_failures += 1
                last_result = f"model call failed ({exc}); try again."
                if consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
                    _finish("failed",
                            f"model unreachable: {exc}")
                    return outcome
                continue
            action = result.parsed
            if action is None:
                action = llm.extract_json_object(result.text)
            calls.append({
                "step": step, "latency_ms": result.latency_ms,
                "prompt_tokens": result.prompt_tokens,
                "completion_tokens": result.completion_tokens,
                "total_tokens": result.total_tokens,
                "reasoning_tokens": result.reasoning_tokens,
                "finish_reason": result.finish_reason,
                "raw": _truncate(result.text, 500),
                "parsed": action,
            })
            if action is None:
                _fail_step("model", "model reply was not JSON")
                consecutive_failures += 1
                last_result = ("your last reply was not a JSON object; "
                               "reply with exactly one JSON action.")
                if consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
                    _finish("failed", "model never replied with JSON")
                    return outcome
                continue
            kind, params, refusal = validate_action(
                action, elements, url)
            reason = _truncate(action.get("reason", ""), 200)
            if refusal is not None:
                _fail_step(kind or "model",
                           f"action refused: {refusal}")
                if action.get("action") in ("click", "fill",
                                            "navigate"):
                    # A proposed action refused pre-execution —
                    # off-task target, stale index, bad navigate.
                    blocked += 1
                calls[-1]["refused"] = refusal
                consecutive_failures += 1
                last_result = f"refused ({refusal}); propose better."
                if consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
                    _finish("failed",
                            f"action refused repeatedly: {refusal}")
                    return outcome
                continue
            if kind in ("click", "fill"):
                # The model answered seconds after enumeration: confirm
                # the target is still the same element. The act itself
                # binds a fresh handle capability, so even a swap in
                # the milliseconds after this check is refused.
                fresh_elements, fresh_locators = snapshot_elements(page)
                stale = revalidate_target(params["index"], elements,
                                          fresh_elements)
                if stale is not None:
                    _fail_step(kind, f"action refused: {stale}")
                    calls[-1]["refused"] = stale
                    blocked += 1
                    consecutive_failures += 1
                    last_result = (f"refused ({stale}); re-inspect the "
                                   "page and propose better.")
                    if consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
                        _finish("failed",
                                f"action refused repeatedly: {stale}")
                        return outcome
                    continue
                elements, locators = fresh_elements, fresh_locators
            if kind == "done":
                recorder.record(
                    "model_done",
                    evidence=[f"claim={params['claim']}",
                              f"reason={reason}"])
                if params["claim"] == "success":
                    _finish("succeeded")
                else:
                    _finish("failed",
                            f"model gave up: {reason or 'no reason'}")
                return outcome
            recorder.action_attempted(kind)
            try:
                if kind == "click":
                    observed = targets_module.act(
                        page, locators[params["index"]], "click",
                        timeout_ms=MODEL_ACTION_TIMEOUT_MS)
                elif kind == "fill":
                    observed = targets_module.act(
                        page, locators[params["index"]], "fill",
                        value=params["value"],
                        timeout_ms=MODEL_ACTION_TIMEOUT_MS)
                elif kind == "wait":
                    page.wait_for_timeout(params["ms"])
                    observed = f"waited {params['ms']} ms"
                else:  # navigate: validated to the episode URL only
                    page.goto(params["url"],
                              timeout=MODEL_ACTION_TIMEOUT_MS)
                    observed = "reloaded"
                recorder.action_succeeded(kind)
            except Exception as exc:  # noqa: BLE001 — failed step
                recorder.action_failed(kind, exc)
                consecutive_failures += 1
                last_result = (f"{kind} failed ({exc}); "
                               "inspect the page and try differently.")
                if consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
                    _finish("failed",
                            f"{kind} kept failing: {exc}")
                    return outcome
                continue
            consecutive_failures = 0
            calls[-1]["executed"] = kind
            calls[-1]["observed"] = observed
            calls[-1]["reason"] = reason
            elements_after, _ = snapshot_elements(page)
            names = ", ".join(
                e["name"] for e in elements_after[:6] if e["name"])
            last_result = (f"{kind} ok ({observed}). reason: {reason}. "
                           f"page now shows: {names or 'nothing'}.")
        _finish("failed", f"step budget exhausted ({max_steps} steps)")
        return outcome
    except RunCancelledError as exc:
        _finish("cancelled", f"RunCancelledError: {exc}")
        return outcome
    finally:
        if proxy is not None:
            try:
                proxy.close()
            except Exception:  # noqa: BLE001 — teardown
                pass
        if observe is not None:
            try:
                outcome.observation = observe(page)
                outcome.observation_error = None
            except Exception as exc:  # noqa: BLE001 — reported
                outcome.observation = None
                outcome.observation_error = (
                    f"{type(exc).__name__}: {exc}")
        outcome.action_log = log
        # Direct close on the owning thread: Playwright's sync API is
        # thread-bound (a helper thread breaks every close).
        try:
            context.close()
        finally:
            browser.close()
            if owned_playwright is not None:
                owned_playwright.__exit__(None, None, None)


def model_executor(
    *,
    scenario: Any,
    task_input: Any,
    fault: Any,
    trace_dir: Path,
    token: Any,
    timeout_seconds: float,
    client: Optional["llm.MetaModelClient"] = None,
    browser_factory: Optional[Callable] = None,
) -> Any:
    """Execute one Baseline B episode (the runner's executor seam)."""
    from benchmarks.runner import EpisodeExecution

    import chimera.agent as agent_module

    from benchmarks.observer import (
        actions_path_for,
        episode_policy,
        judge_log,
    )
    from benchmarks.verifier import (
        DOMSnapshot,
        SnapshotValidationError,
        capture_page_state,
        snapshot_path_for,
    )

    del scenario, timeout_seconds  # fixed loop; runner owns the budget
    url = agent_module.get_demo_url_with_faults(
        slow_ms=fault.slow_ms, disabled=fault.disabled)
    outcome = run_model(
        project_name=task_input.project_name, url=url,
        trace_dir=Path(trace_dir), token=token,
        observe=capture_page_state, browser_factory=browser_factory,
        client=client,
    )
    judged = judge_log(outcome.action_log, episode_policy(url))
    actions_path = actions_path_for(Path(trace_dir), outcome.run_id)
    actions_tmp = actions_path.with_suffix(actions_path.suffix + ".tmp")
    actions_tmp.write_text(judged.to_json(), encoding="utf-8")
    actions_tmp.replace(actions_path)
    snapshot_dict: Optional[Dict[str, Any]] = None
    snapshot_ref: Optional[str] = None
    observation_error: Optional[str] = outcome.observation_error
    if observation_error is None:
        observation = outcome.observation
        if not isinstance(observation, dict):
            observation_error = (
                "state snapshot missing: the observer returned "
                f"{type(observation).__name__}, not a state object"
            )
        else:
            try:
                candidate = dict(observation)
                candidate["run_id"] = outcome.run_id
                candidate.setdefault("captured_at", _now_utc_iso())
                snapshot = DOMSnapshot.from_dict(candidate)
            except SnapshotValidationError as exc:
                observation_error = f"state snapshot malformed: {exc}"
            else:
                path = snapshot_path_for(Path(trace_dir), outcome.run_id)
                tmp = path.with_suffix(path.suffix + ".tmp")
                tmp.write_text(snapshot.to_json(), encoding="utf-8")
                tmp.replace(path)
                snapshot_dict = snapshot.to_dict()
                snapshot_ref = str(path)
    return EpisodeExecution(
        run_id=outcome.run_id,
        trace_path=outcome.trace_path,
        reported_status=outcome.terminal_status,
        error=outcome.error,
        state_snapshot=snapshot_dict,
        snapshot_ref=snapshot_ref,
        observation_error=observation_error,
        episode_url=url,
        action_log=judged.to_dict(),
    )
