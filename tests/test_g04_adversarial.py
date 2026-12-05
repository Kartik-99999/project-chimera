"""G04 adversarial battery: every contract under hostile evidence.

Positive fixtures prove legitimate runs still verify; negative,
missing, wrong-run, stale, malformed, contradictory, duplicate, and
wrong-origin cases prove each judge fails closed; malformed harness
input (expected) raises ContractError loudly instead of misjudging.
"""

import json

import pytest

from benchmarks import contracts as contracts_module
from benchmarks.contracts import ContractError

NOW = "2026-12-05T12:00:00.000Z"
OLD = "2020-01-01T00:00:00.000Z"


@pytest.fixture(scope="module", autouse=True)
def _registry():
    contracts_module.default_registry()
    assert len(contracts_module.registered_contracts()) == 16


def _stages(**states):
    return [{"stage": name, "state": state}
            for name, state in states.items()]


def _snap(run_id="r", captured_at=NOW, **extra):
    snap = {"run_id": run_id, "captured_at": captured_at}
    snap.update(extra)
    return snap


BACKPACK = "Sauce Labs Backpack"
HEADER = "Thank you for your order!"

# -- positive fixtures: (contract, stages, expected) -----------------------
# Each must verify with every check satisfied.

POSITIVE = {
    "sauce": (
        _stages(
            login={"logged_in": True},
            inventory={"items": [
                {"name": BACKPACK, "price": "$29.99"}]},
            cart={"reached": True, "items": [
                {"name": BACKPACK, "qty": "1"}]},
            info={"accepted": True},
            complete={"confirmation_visible": True,
                      "confirmation_text": HEADER}),
        {"username": "standard_user", "items": [BACKPACK],
         "sort": "none"}),
    "sauce-stress": (
        _stages(
            login={"logged_in": True, "login_ms": 120},
            inventory={"images": [{"src": "a.png"},
                                  {"src": "b.png"}]},
            cart={"reached": True, "items": [
                {"name": BACKPACK, "qty": "1"}]},
            complete={"confirmation_visible": True,
                      "confirmation_text": HEADER}),
        {"added": [BACKPACK], "sort": "none"}),
    "flipkart": (
        _stages(
            search={"results": [
                {"href": "/p/x?pid=1",
                 "title": "Laptop Pro 15 inch gaming laptop"}]},
            product={"url": "https://flipkart.com/p/x",
                     "title": "Laptop Pro 15 inch gaming laptop",
                     "added": True},
            cart={"items": [
                {"name": "Laptop Pro 15 inch gaming laptop",
                 "qty": "1"}]}),
        {"query": "laptop", "pick": 1}),
    "wiki": (
        _stages(
            search={"results": [{"title": "Badminton"}],
                    "redirected": False},
            article={"heading": "Badminton",
                     "summary": "x" * 40}),
        {"query": "badminton", "pick": 1}),
    "wikt": (
        _stages(entry={"heading": "run", "missing": False,
                       "definitions": 2}),
        {"word": "run"}),
    "pypi": (
        _stages(package={"name": "requests", "version": "2.0",
                         "summary": "x" * 10}),
        {"package": "requests"}),
    "bbc": (
        _stages(section={
            "heading": "News", "url": "https://www.bbc.com/news",
            "headlines": ["a", "b"]}),
        {"section": "news"}),
    "github": (
        _stages(profile={"nickname": "octo", "name": "Octo Cat"}),
        {"username": "octo"}),
    "crates": (
        _stages(crate={"name": "serde", "version": "1.0",
                       "summary": "x" * 10}),
        {"crate": "serde"}),
    "weather": (
        _stages(forecast={
            "heading": "London",
            "url": "https://www.bbc.com/weather/2643743",
            "temps": ["12C"]}),
        {"city": "london"}),
    "gsearch": (
        _stages(search={
            "count": 2,
            "url": "https://github.com/search?q=chimera",
            "served": True, "titles": ["a/b"]}),
        {"query": "chimera"}),
    "steam": (
        _stages(
            search={"results": [{"name": "Portal"}], "count": 1},
            game={"name": "Portal", "price": "$9.99"}),
        {"query": "portal", "pick": 1}),
    "arxiv": (
        _stages(search={
            "count": 1,
            "url": "https://arxiv.org/search/?query=atari",
            "titles": ["Atari"]}),
        {"query": "atari"}),
    "so": (
        _stages(search={
            "count": 1,
            "url": "https://stackoverflow.com/search?q=python",
            "titles": ["Q"]}),
        {"query": "python"}),
    "amazon": (
        _stages(
            search={"results": [{"name": "Echo Dot Kids Edition "
                                          "with parental controls"}],
                    "count": 1},
            product={"name": "Echo Dot Kids Edition with parental "
                             "controls",
                     "price": "$59.99"}),
        {"query": "echo", "pick": 1}),
}


def test_positive_fixtures_verify():
    for name, (stages, expected) in POSITIVE.items():
        result = contracts_module.judge_contract(
            name, _snap(), stages, expected, run_id="r",
            run_started=NOW)
        assert result.status == "verified", name
        assert result.all_satisfied is True, (
            name, [c.to_dict() for c in result.checks])


def test_negative_evidence_is_verified_failure():
    # Wrong product name on the page: decisive failure, not abstention.
    stages, expected = POSITIVE["pypi"]
    bad = _stages(package={"name": "nope", "version": "2.0",
                           "summary": "x" * 10})
    result = contracts_module.judge_contract(
        "pypi", _snap(), bad, expected, run_id="r")
    assert result.status == "verified"
    assert result.all_satisfied is False
    # Empty results where the pick was promised: failure, not a crash.
    stages, expected = POSITIVE["steam"]
    bad = _stages(search={"results": [], "count": 0}, game={})
    result = contracts_module.judge_contract(
        "steam", _snap(), bad, expected, run_id="r")
    assert result.status == "verified"
    assert result.all_satisfied is False


def test_missing_evidence_abstains_everywhere():
    for name in POSITIVE:
        result = contracts_module.judge_contract(
            name, None, [], {}, run_id="r")
        assert result.status == "unavailable", name
        assert result.all_satisfied is None, name


def test_missing_stage_abstains_that_check():
    # A captured snapshot with stages for OTHER steps: the missing
    # step's check abstains (None) instead of failing — missing
    # evidence is not failure evidence (review finding, fixed).
    stages, expected = POSITIVE["sauce"]
    login_only = [e for e in stages if e["stage"] == "login"]
    result = contracts_module.judge_contract(
        "sauce", _snap(), login_only, expected, run_id="r")
    assert result.status == "verified"
    got = {c.check_id: c.satisfied for c in result.checks}
    assert got["S1"] is True
    assert got["S3"] is None
    assert got["S4"] is None
    assert got["S5"] is None
    assert result.all_satisfied is None
    # Same for a lookup contract: article without search.
    result = contracts_module.judge_contract(
        "wiki", _snap(),
        [{"stage": "article",
          "state": {"heading": "Badminton", "summary": "x" * 40}}],
        {"query": "badminton", "pick": 1}, run_id="r")
    got = {c.check_id: c.satisfied for c in result.checks}
    assert got == {"WI1": None, "WI2": False}
    # And the reverse: search without article.
    result = contracts_module.judge_contract(
        "wiki", _snap(),
        [{"stage": "search",
          "state": {"results": [{"title": "Badminton"}]}}],
        {"query": "badminton", "pick": 1}, run_id="r")
    got = {c.check_id: c.satisfied for c in result.checks}
    assert got == {"WI1": True, "WI2": None}


def test_truthy_served_string_does_not_verify():
    # Preserved review fix: served="false" (truthy string) must fail.
    result = contracts_module.judge_contract(
        "gsearch", _snap(),
        [{"stage": "search", "state": {
            "count": 2, "served": "false",
            "url": "https://github.com/search?q=chimera",
            "titles": ["a/b"]}}],
        {"query": "chimera"}, run_id="r")
    assert result.status == "verified"
    assert result.all_satisfied is False


def test_confirmation_header_must_match_exactly():
    # Preserved review fix: any visible text is not a confirmation.
    stages, expected = POSITIVE["sauce"]
    states = {e["stage"]: dict(e["state"]) for e in stages}
    states["complete"]["confirmation_text"] = "Thanks!"
    forged = [{"stage": k, "state": v} for k, v in states.items()]
    result = contracts_module.judge_contract(
        "sauce", _snap(), forged, expected, run_id="r")
    s5 = next(c for c in result.checks if c.check_id == "S5")
    assert s5.satisfied is False


def test_wrong_run_snapshot_is_unavailable():
    for name, (stages, expected) in POSITIVE.items():
        result = contracts_module.judge_contract(
            name, _snap(run_id="someone-else"), stages, expected,
            run_id="r")
        assert result.status == "unavailable", name
        assert "someone-else" in result.unavailable_reason, name


def test_stale_snapshot_is_unavailable():
    for name, (stages, expected) in POSITIVE.items():
        result = contracts_module.judge_contract(
            name, _snap(captured_at=OLD), stages, expected,
            run_id="r", run_started=NOW)
        assert result.status == "unavailable", name
        assert "stale" in result.unavailable_reason, name


# -- malformed harness input: loud ContractError, never a verdict ---------

BAD_EXPECTED = {
    # bool is not an integer; strings and nulls are not integers.
    "wiki": [{"pick": True}, {"pick": "1"}, {"pick": 0},
             {"pick": None}],
    "flipkart": [{"pick": True}, {"pick": "x"}],
    "amazon": [{"pick": False}, {"pick": 1.5}],
    "steam": [{"pick": "1"}],
    "sauce": [{"items": "nope"}, {"items": None}, {},
              {"items": ["a"], "sort": "sideways"},
              {"items": ["a"], "sort": 5}],
    "sauce-stress": [{"added": "x"}, {"added": [1]},
                     {"added": [], "remaining": "x"}],
    "pypi": [{"package": 123}, {"package": None}, {}],
    "crates": [{"crate": ["serde"]}, {}],
    "github": [{"username": True}, {}],
    "wikt": [{"word": 5}, {}],
    "bbc": [{"section": "sports"}, {"section": None}, {}],
    "weather": [{"city": "atlantis"}, {"city": 7}, {}],
    "arxiv": [{"query": None}, {"query": 42}, {}],
    "gsearch": [{"query": ["chimera"]}, {}],
    "so": [{"query": ""}, {}],
}


def test_malformed_expected_raises():
    for name, cases in BAD_EXPECTED.items():
        stages, _good = POSITIVE[name]
        for bad in cases:
            with pytest.raises(ContractError, match="expected"):
                contracts_module.judge_contract(
                    name, _snap(), stages, bad, run_id="r")


# -- malformed evidence: fail closed, never traceback ---------------------

HOSTILE_STATE_LISTS = [
    "notalist", 42, True, None, [["nested"]],
    [{"name": None, "qty": []}], ["str-item"], [None],
]

HOSTILE_COUNTS = ["x", [1], {"n": 1}, True, False, 1.5, None]


def test_malformed_evidence_never_tracebacks():
    for name, (stages, expected) in POSITIVE.items():
        for hostile in HOSTILE_STATE_LISTS + [{}, {"x": object()}]:
            states = [{"stage": "s", "state": hostile}]
            try:
                result = contracts_module.judge_contract(
                    name, _snap(), states, expected, run_id="r")
            except ContractError:
                continue  # explicit refusal is fail-closed
            assert result.status in ("verified", "unavailable"), name
            if result.status == "verified":
                # Garbage must never verify as success.
                assert result.all_satisfied is not True, (
                    name, hostile)


def test_count_traps():
    # Bool/float/garbage counts decode to 0 (failure), never crash;
    # digit strings decode (hand-made artifacts stay readable).
    for name in ("arxiv", "gsearch", "so"):
        stages, expected = POSITIVE[name]
        for bad in HOSTILE_COUNTS:
            states = [{"stage": "search", "state": {
                "count": bad, "url": "https://x.example/",
                "titles": []}}]
            result = contracts_module.judge_contract(
                name, _snap(), states, expected, run_id="r")
            assert result.status == "verified", (name, bad)
            assert result.all_satisfied is False, (name, bad)
    good = [{"stage": "search", "state": {
        "count": "3",
        "url": "https://arxiv.org/search/?query=atari",
        "titles": ["t"]}}]
    result = contracts_module.judge_contract(
        "arxiv", _snap(), good, {"query": "atari"}, run_id="r")
    assert result.all_satisfied is True


def test_depth_bomb_rejected():
    deep: object = {}
    for _ in range(60):
        deep = {"nest": deep}
    with pytest.raises(ContractError, match="nests past"):
        contracts_module.judge_contract(
            "pypi", {"run_id": "r", "deep": deep}, [], {},
            run_id="r")


def test_oversized_stages_file_rejected(tmp_path):
    path = tmp_path / "big.stages.json"
    path.write_text(json.dumps({"stages": [{"s": "x" * (9 * 1024 * 1024)}]}))
    with pytest.raises(ContractError, match="exceeds"):
        contracts_module.read_stages_file(str(path))
    # ... while unreadable/missing files yield [] (abstain downstream).
    assert contracts_module.read_stages_file(str(tmp_path / "no.json")) == []
    notjson = tmp_path / "n.stages.json"
    notjson.write_text("[1,2]")
    assert contracts_module.read_stages_file(str(notjson)) == []
    assert contracts_module.read_stages_file(None) == []
    assert contracts_module.read_stages_file(42) == []


# -- duplicates + contradictions: last capture wins, deterministically ----


def test_stage_states_last_wins_and_skips_garbage():
    states = contracts_module.stage_states([
        {"stage": "a", "state": {"x": 1}},
        "junk",
        {"stage": "a", "state": {"x": 2}},
        {"stage": "b"},
        {"state": {"orphan": True}},
        {"stage": None, "state": {"noname": True}},
        {"stage": "c", "state": "notadict"},
    ])
    assert states == {"a": {"x": 2}}


def test_duplicate_cart_stage_last_wins():
    _stages_pos, expected = POSITIVE["sauce"]
    login = {"logged_in": True}
    full = {"reached": True, "items": [
        {"name": BACKPACK, "qty": "1"}]}
    empty = {"reached": True, "items": []}
    dup = _stages(
        login=login,
        inventory={"items": [{"name": BACKPACK, "price": "$1"}]},
        cart=full,
        info={"accepted": True},
        complete={"confirmation_visible": True,
                  "confirmation_text": HEADER},
    ) + [{"stage": "cart", "state": empty}]
    result = contracts_module.judge_contract(
        "sauce", _snap(), dup, expected, run_id="r")
    s3 = next(c for c in result.checks if c.check_id == "S3")
    assert s3.satisfied is False  # the later (empty) capture decides


# -- wrong-origin evidence fails (URL-validating judges) -------------------

WRONG_ORIGIN = {
    "arxiv": ("search", "https://evil.example/search/?query=atari"),
    "gsearch": ("search", "https://evil.example/search?q=chimera"),
    "so": ("search", "http://stackoverflow.com/search?q=python"),
    "bbc": ("section", "https://evil.example/news"),
    "weather": ("forecast", "http://www.bbc.com/weather/2643743"),
}


def test_wrong_origin_evidence_fails():
    for name, (stage, url) in WRONG_ORIGIN.items():
        stages, expected = POSITIVE[name]
        states = {e["stage"]: dict(e["state"]) for e in stages}
        states[stage]["url"] = url
        forged = [{"stage": k, "state": v}
                  for k, v in states.items()]
        result = contracts_module.judge_contract(
            name, _snap(), forged, expected, run_id="r")
        assert result.status == "verified", name
        assert result.all_satisfied is False, (
            name, [c.to_dict() for c in result.checks])


def test_legacy_path_stale_and_malformed_expected():
    from benchmarks import verifier as verifier_module

    snap = {"run_id": "r", "confirmation_visible": True,
            "items": ["Acme"], "captured_at": OLD}
    stale = verifier_module.verify_postconditions(
        snapshot=snap, expected_stored_name="Acme",
        snapshot_ref="s", run_id="r", run_started=NOW)
    assert stale.status == "unavailable"
    assert "stale" in (stale.unavailable_reason or "")
    bad = verifier_module.verify_postconditions(
        snapshot=_snap(), expected_stored_name=123,  # type: ignore[arg-type]
        snapshot_ref="s", run_id="r")
    assert bad.status == "unavailable"
    assert "malformed" in (bad.unavailable_reason or "")
