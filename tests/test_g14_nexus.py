"""G14: model-agnostic orchestration — typed providers, budgets,
deterministic orchestration, bounded parallelism.

No test needs a key or the internet: fakes, the shared llm
FakeTransport, and a localhost stub server prove every contract.
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from chimera import llm as llm_module
from nexus import demo as demo_module
from nexus import providers as providers_module
from nexus.orchestrator import (
    CancellationToken,
    CredentialScope,
    ParallelRunner,
    TaskRunner,
    Validator,
)
from nexus.policy import (
    Budget,
    BudgetExhaustedError,
    FallbackRefusedError,
    SelectionPolicy,
    UsageLedger,
)
from nexus.providers import (
    FakeProvider,
    MetaAdapter,
    OllamaAdapter,
    OpenAICompatAdapter,
    ProposalRequest,
    ProviderError,
    ProviderMalformedError,
    ProviderTimeoutError,
    ProviderUnavailableError,
)


def _req(*texts):
    return ProposalRequest(messages=tuple(
        {"role": "user", "content": t} for t in texts))


def _chat_body(text, model="m"):
    return {"id": "r", "object": "chat.completion", "model": model,
            "choices": [{"index": 0,
                         "message": {"role": "assistant",
                                     "content": text},
                         "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 3, "completion_tokens": 7,
                      "total_tokens": 10}}


# -- fake contract -------------------------------------------------------


def test_fake_provider_is_labeled_and_recorded():
    fake = FakeProvider(name="fake/test", model="fake-9",
                        script=["hi", {"a": 1},
                                ProviderTimeoutError("t")],
                        prompt_tokens=4, completion_tokens=6)
    first = fake.propose(_req("q1"))
    assert first.provider == "fake/test"
    assert first.model == "fake-9"
    assert first.parsed is None
    second = fake.propose(_req("q2"))
    assert second.parsed == {"a": 1}
    assert (second.prompt_tokens, second.completion_tokens) == (4, 6)
    with pytest.raises(ProviderTimeoutError):
        fake.propose(_req("q3"))
    assert [r.messages[0]["content"] for r in fake.calls] == \
        ["q1", "q2", "q3"]
    with pytest.raises(ProviderError):
        FakeProvider(script=[])
    with pytest.raises(ProviderError):
        ProposalRequest(messages=())
    with pytest.raises(ProviderError):
        ProposalRequest(messages=({"role": "wizard",
                                   "content": "x"},))


# -- Meta adapter reuses the shared client --------------------------------


def test_meta_adapter_maps_results_and_errors():
    transport = llm_module.FakeTransport(
        [_chat_body('{"op": "finish", "args": {}}')])
    client = llm_module.MetaModelClient(
        api_key="sk-test-9f2", transport=transport, max_retries=0)
    adapter = MetaAdapter(client)
    proposal = adapter.propose(_req("go"))
    assert proposal.parsed == {"op": "finish", "args": {}}
    assert proposal.provider == "meta"
    assert (proposal.prompt_tokens, proposal.completion_tokens) == (3, 7)
    sent = transport.requests[0]
    assert sent["url"].endswith("/chat/completions")
    assert sent["headers"]["Authorization"] == "Bearer sk-test-9f2"
    assert "sk-test-9f2" not in json.dumps(sent["json"])

    def timeouts():
        bad = llm_module.FakeTransport(
            [llm_module.TransportTimeout("slow")])
        MetaAdapter(llm_module.MetaModelClient(
            api_key="k", transport=bad,
            max_retries=0)).propose(_req("q"))

    with pytest.raises(ProviderTimeoutError):
        timeouts()

    def garbage():
        bad = llm_module.FakeTransport(
            [llm_module.HTTPResponse(status=200, headers={},
                                     body=b"not json")])
        MetaAdapter(llm_module.MetaModelClient(
            api_key="k", transport=bad,
            max_retries=0)).propose(_req("q"))

    with pytest.raises(ProviderMalformedError):
        garbage()

    def refused():
        bad = llm_module.FakeTransport(
            [llm_module.TransportError("dns")])
        MetaAdapter(llm_module.MetaModelClient(
            api_key="k", transport=bad,
            max_retries=0)).propose(_req("q"))

    with pytest.raises(ProviderUnavailableError):
        refused()


# -- Ollama adapter: loopback-only, stub-proven ---------------------------


class _StubHandler(BaseHTTPRequestHandler):
    mode = "ok"

    def log_message(self, *args):
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        if _StubHandler.mode == "sleep":
            import time as _time

            _time.sleep(5)
        payload = {"id": "s", "object": "chat.completion",
                   "model": "stub",
                   "choices": [{"index": 0,
                                "message": {"role": "assistant",
                                            "content": '{"ok": true}'},
                                "finish_reason": "stop"}],
                   "usage": {"prompt_tokens": 1,
                             "completion_tokens": 1,
                             "total_tokens": 2}}
        if _StubHandler.mode == "garbage":
            raw = b"{oops"
        else:
            raw = json.dumps(payload).encode()
        data = json.loads(body.decode())
        assert data["model"] == "stub-model"
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


@pytest.fixture()
def stub_base():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _StubHandler)
    thread = threading.Thread(target=server.serve_forever,
                              daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/v1"
    finally:
        server.shutdown()
        server.server_close()


def test_ollama_adapter_against_stub(stub_base):
    adapter = OllamaAdapter("stub-model", api_base=stub_base)
    proposal = adapter.propose(_req("hi"))
    assert proposal.parsed == {"ok": True}
    assert proposal.provider == "ollama"
    with pytest.raises(ProviderError, match="loopback"):
        OllamaAdapter("m", api_base="https://example.com/v1")


def test_ollama_stub_malformed_and_timeout(stub_base):
    adapter = OllamaAdapter("stub-model", api_base=stub_base)
    _StubHandler.mode = "garbage"
    try:
        with pytest.raises(ProviderMalformedError):
            adapter.propose(_req("hi"))
    finally:
        _StubHandler.mode = "ok"
    _StubHandler.mode = "sleep"
    try:
        with pytest.raises(ProviderTimeoutError):
            adapter.propose(ProposalRequest(
                messages=({"role": "user", "content": "hi"},),
                timeout=1.0))
    finally:
        _StubHandler.mode = "ok"


def test_openai_compat_adapter_explicit_config():
    transport = llm_module.FakeTransport(
        [_chat_body("{}", model="custom-2")])
    adapter = OpenAICompatAdapter(
        api_key="sk-x", api_base="https://llm.local/v1",
        model="custom-2", transport=transport, max_retries=0)
    proposal = adapter.propose(_req("hi"))
    assert proposal.model == "custom-2"
    sent = transport.requests[0]
    assert sent["url"] == "https://llm.local/v1/chat/completions"
    assert sent["json"]["model"] == "custom-2"
    with pytest.raises(ProviderError):
        OpenAICompatAdapter(api_key="k", api_base="https://x/v1",
                            model="  ", transport=transport)


def test_provider_catalog_is_docs_verified_only():
    assert providers_module.available_providers() == (
        "meta", "ollama", "openai-compat", "fake/demo")


# -- budgets and selection -------------------------------------------------


def test_budget_ledger_and_exhaustion():
    budget = Budget(max_steps=2, max_tokens=10, max_cost_usd=0.01,
                    cost_per_1k_tokens=1.0)
    ledger = UsageLedger()
    ledger.steps = 1
    ledger.check(budget)
    ledger.record_call("p", "m", 6, 4, 1.0, 0.5)
    assert ledger.tokens == 10
    with pytest.raises(BudgetExhaustedError, match="token"):
        ledger.check(budget)
    with pytest.raises(BudgetExhaustedError):
        Budget(max_steps=0)


def test_selection_failover_logs_and_freezes():
    primary = FakeProvider(name="fake/a")
    backup = FakeProvider(name="fake/b")
    policy = SelectionPolicy(primary, [backup])
    assert policy.current is primary
    assert policy.failover("timeout", 3) is backup
    assert policy.changes[-1] == {
        "from": "fake/a/fake-1", "to": "fake/b/fake-1",
        "reason": "timeout", "step": 3}
    with pytest.raises(FallbackRefusedError, match="no fallback"):
        policy.failover("again", 4)
    frozen = SelectionPolicy(primary, [backup], frozen=True)
    with pytest.raises(FallbackRefusedError, match="frozen"):
        frozen.failover("timeout", 1)


# -- no-key deterministic workflow ------------------------------------------


def _runner(script, **budget_over):
    budget = Budget(max_steps=10, max_time_s=60,
                    max_tokens=100000, max_cost_usd=10.0)
    for key, value in budget_over.items():
        setattr(budget, key, value)
    return TaskRunner(
        SelectionPolicy(FakeProvider(script=script)),
        budget, Validator(demo_module.OPS),
        demo_module.execute, demo_module.verify)


def _transcript(result):
    return [(r.action.op if r.action else None,
             r.action.args if r.action else None, r.outcome)
            for r in result.steps]


def test_no_key_workflow_succeeds_and_repeats():
    expected = {"name": "Acme", "email": "a@x.io"}
    left = _runner(demo_module.script_for(expected)).run(
        "fill the form", demo_module.new_state(expected))
    assert left.terminal == "success"
    assert left.verdict == "verified-success"
    assert left.prompt_version == "nexus-prompt/1"
    right = _runner(demo_module.script_for(expected)).run(
        "fill the form", demo_module.new_state(expected))
    assert _transcript(right) == _transcript(left)
    assert right.terminal == "success"


def test_planner_cannot_declare_the_verdict():
    """A 'done' claim on wrong work still fails: the verifier decides."""
    expected = {"name": "Acme"}
    script = [{"op": "fill",
               "args": {"field": "name", "value": "WRONG"}},
              {"op": "finish", "args": {}}]
    result = _runner(script).run("fill it",
                                 demo_module.new_state(expected))
    assert result.terminal == "failure"
    assert result.verdict == "verified-failure"


def test_terminal_vocabulary_is_rejected():
    for bad in ({"verdict": "verified-success"},
                {"op": "fill", "args": {"field": "a", "value": "b"},
                 "status": "success"},
                {"op": "drop-table", "args": {}},
                {"op": "fill", "args": {"field": "a"}},
                "just text"):
        result = _runner([bad]).run(
            "x", demo_module.new_state({"a": "b"}))
        assert result.terminal == "unavailable", bad
        assert result.steps[-1].outcome == "rejected"


def test_provider_failure_modes_terminate_safely():
    expected = {"a": "b"}
    script = [ProviderTimeoutError("slow"),
              {"op": "finish", "args": {}}]
    runner = TaskRunner(
        SelectionPolicy(
            FakeProvider(script=script),
            [FakeProvider(script=demo_module.script_for(expected))]),
        Budget(), Validator(demo_module.OPS),
        demo_module.execute, demo_module.verify)
    result = runner.run("x", demo_module.new_state(expected))
    assert result.terminal == "success"
    assert len(runner._selection.changes) == 2
    assert "Timeout" in runner._selection.changes[1]["reason"]
    # No fallback left: safe unavailable, partial trail kept.
    lone = _runner([ProviderUnavailableError("down")]).run(
        "x", demo_module.new_state(expected))
    assert lone.terminal == "unavailable"
    assert lone.verdict == "insufficient-evidence"
    malformed = _runner(["this is not json at all"]).run(
        "x", demo_module.new_state(expected))
    assert malformed.terminal == "unavailable"


def test_budgets_terminate_without_overrun():
    expected = {"a": "1", "b": "2", "c": "3"}
    result = _runner(demo_module.script_for(expected),
                     max_steps=2).run(
        "x", demo_module.new_state(expected))
    assert result.terminal == "unavailable"
    assert len(result.steps) == 2
    assert result.ledger.steps == 2
    result = _runner(demo_module.script_for(expected),
                     max_tokens=1).run(
        "x", demo_module.new_state(expected))
    assert result.terminal == "unavailable"


def test_cancellation_is_safe_and_immediate():
    expected = {"a": "b"}
    token = CancellationToken()
    token.cancel()
    result = _runner(demo_module.script_for(expected)).run(
        "x", demo_module.new_state(expected), token=token)
    assert result.terminal == "cancelled"
    assert result.cancelled is True
    assert result.steps == []
    calls = []

    def cancelling(action, state):
        calls.append(action.op)
        token2.cancel()
        return demo_module.execute(action, state)

    token2 = CancellationToken()
    runner = TaskRunner(
        SelectionPolicy(
            FakeProvider(
                script=demo_module.script_for(expected))),
        Budget(), Validator(demo_module.OPS),
        cancelling, demo_module.verify)
    result = runner.run("x", demo_module.new_state(expected),
                        token=token2)
    assert result.terminal == "cancelled"
    assert calls == ["fill"]


# -- bounded parallelism ----------------------------------------------------


def test_parallel_disjoint_fields_merge_cleanly():
    expected = {"a": "1", "b": "2"}
    agents = {"a1": CredentialScope("a1", ("fill",)),
              "a2": CredentialScope("a2", ("fill",))}
    selections = {
        "a1": SelectionPolicy(FakeProvider(script=[
            {"op": "fill", "args": {"field": "a", "value": "1"}},
            {"op": "finish", "args": {}}])),
        "a2": SelectionPolicy(FakeProvider(script=[
            {"op": "fill", "args": {"field": "b", "value": "2"}},
            {"op": "finish", "args": {}}]))}
    budgets = {"a1": Budget(), "a2": Budget()}
    merged = ParallelRunner(
        Validator(demo_module.OPS), demo_module.execute,
        demo_module.verify, max_workers=2).run(
        agents, selections, budgets, "fill",
        demo_module.new_state(expected))
    assert merged["conflicts"] == []
    assert merged["verdict"] == "verified-success"


def test_parallel_conflict_is_deterministic():
    agents = {"a1": CredentialScope("a1", ("fill",)),
              "a2": CredentialScope("a2", ("fill",))}
    budgets = {"a1": Budget(), "a2": Budget()}
    for _ in range(3):
        selections = {
            name: SelectionPolicy(FakeProvider(script=[
                {"op": "fill",
                 "args": {"field": "a", "value": name}},
                {"op": "finish", "args": {}}]))
            for name in agents}
        merged = ParallelRunner(
            Validator(demo_module.OPS), demo_module.execute,
            demo_module.verify, max_workers=2).run(
            agents, selections, budgets, "fill",
            demo_module.new_state({"a": "a1"}))
        assert merged["conflicts"] == [
            {"resource": "a", "winner": "a1", "loser": "a2"}]


def test_parallel_respects_worker_bound_and_scopes():
    active = 0
    peak = 0
    guard = threading.Lock()

    def tracked(action, state):
        nonlocal active, peak
        with guard:
            active += 1
            peak = max(peak, active)
        try:
            import time as _time

            _time.sleep(0.2)
            return demo_module.execute(action, state)
        finally:
            with guard:
                active -= 1

    agents = {f"a{i}": CredentialScope(f"a{i}", ("fill",))
              for i in range(4)}
    selections = {
        name: SelectionPolicy(FakeProvider(script=[
            {"op": "fill",
             "args": {"field": name, "value": "v"}},
            {"op": "finish", "args": {}}]))
        for name in agents}
    budgets = {name: Budget() for name in agents}
    ParallelRunner(
        Validator(demo_module.OPS), tracked,
        demo_module.verify, max_workers=2).run(
        agents, selections, budgets, "fill",
        demo_module.new_state({}))
    assert peak <= 2
    # A scope without the op rejects the agent's proposals.
    narrow = {"solo": CredentialScope("solo", ())}
    merged = ParallelRunner(
        Validator(demo_module.OPS), demo_module.execute,
        demo_module.verify, max_workers=1).run(
        narrow,
        {"solo": SelectionPolicy(FakeProvider(script=[
            {"op": "fill",
             "args": {"field": "a", "value": "v"}}]))},
        {"solo": Budget()}, "fill", demo_module.new_state({}))
    assert merged["results"]["solo"].terminal == "unavailable"
