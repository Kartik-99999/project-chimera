"""M4-G11: live-path cost and approval-gate tests (synthetic only).

These tests cover estimation math, ceiling enforcement, and
approval refusal paths. They buy no tokens, touch no network,
and need no key. A mock-provider run is NOT a live trial and
nothing here is presented as one: G11 execution is BLOCKED
pending owner approval + credentials + budget.
"""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

LIVE = Path(__file__).resolve().parent.parent / "experiments" \
    / "live-model-v1"


def _load(name):
    spec = importlib.util.spec_from_file_location(
        f"live_{name}", LIVE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


cost = _load("cost")
# Unify exception identity: run_live does a sibling `import cost`,
# so it must resolve to this same module object.
sys.modules.setdefault("cost", cost)
run_live = _load("run_live")


def _approval(**over):
    base = {
        "provider": "meta-model-api",
        "model": "muse-spark-1.3",
        "spend_ceiling_usd": 25.0,
        "max_episodes": 12,
        "max_input_tokens_per_episode": 60000,
        "max_output_tokens_per_episode": 12000,
        "cached_fraction_assumed": 0.0,
        "data_scope": "fixtures only",
        "stop_conditions": "ceiling/3-unreachable/violation",
        "rates_confirmed_from": "test fixture",
        "approved_by": "test owner",
        "approved_at": "2026-12-12",
    }
    base.update(over)
    return base


def _write(tmp_path, obj, name="approval.json"):
    path = tmp_path / name
    path.write_text(json.dumps(obj), encoding="utf-8")
    return path


# -- estimator -------------------------------------------------------


def test_estimate_worst_case_no_cache():
    quote = cost.estimate_usd(
        model="muse-spark-1.3", episodes=12,
        max_input_tokens=60000, max_output_tokens=12000)
    assert quote["per_episode_usd"] == pytest.approx(0.126)
    assert quote["total_usd"] == pytest.approx(1.512)


def test_estimate_cached_fraction():
    quote = cost.estimate_usd(
        model="muse-spark-1.3", episodes=1,
        max_input_tokens=60000, max_output_tokens=12000,
        cached_fraction=0.5)
    assert quote["total_usd"] == pytest.approx(0.093)


def test_estimate_rejects_bad_inputs():
    with pytest.raises(cost.CostError):
        cost.estimate_usd(model="muse-spark-1.3", episodes=0,
                          max_input_tokens=1, max_output_tokens=1)
    with pytest.raises(cost.CostError):
        cost.estimate_usd(model="muse-spark-1.3", episodes=1,
                          max_input_tokens=-1,
                          max_output_tokens=1)
    with pytest.raises(cost.CostError):
        cost.estimate_usd(model="muse-spark-1.3", episodes=1,
                          max_input_tokens=1, max_output_tokens=1,
                          cached_fraction=1.5)


def test_unknown_model_and_contributor_refused():
    with pytest.raises(cost.CostError, match="no verified rate"):
        cost.rates_for("muse-spark-9.9")
    with pytest.raises(cost.CostError, match="Contributor"):
        cost.rates_for("muse-spark-1.3-contributor")


def test_ceiling_pass_and_overrun():
    ok = cost.check_ceiling(
        model="muse-spark-1.3", episodes=12,
        max_input_tokens=60000, max_output_tokens=12000,
        cached_fraction=0.0, ceiling_usd=25.0)
    assert ok["ceiling_usd"] == 25.0
    with pytest.raises(cost.CostError, match="exceeds"):
        cost.check_ceiling(
            model="muse-spark-1.3", episodes=1200,
            max_input_tokens=60000, max_output_tokens=12000,
            cached_fraction=0.0, ceiling_usd=25.0)


def test_actual_usd_and_missing_usage_abort():
    usd = cost.actual_usd(
        model="muse-spark-1.3",
        usage={"prompt_tokens": 8000, "completion_tokens": 2000},
        cached_input_tokens=4000)
    assert usd == pytest.approx(
        (4000 / 1e6 * 1.25) + (4000 / 1e6 * 0.15)
        + (2000 / 1e6 * 4.25))
    with pytest.raises(cost.CostError, match="prompt_tokens"):
        cost.actual_usd(model="muse-spark-1.3",
                        usage={"completion_tokens": 5})
    with pytest.raises(cost.CostError, match="completion_tokens"):
        cost.actual_usd(model="muse-spark-1.3",
                        usage={"prompt_tokens": 5,
                               "completion_tokens": None})
    with pytest.raises(cost.CostError, match="cached_input"):
        cost.actual_usd(
            model="muse-spark-1.3",
            usage={"prompt_tokens": 5, "completion_tokens": 5},
            cached_input_tokens=6)


# -- approval gate ---------------------------------------------------


def test_valid_approval_loads_and_quotes(tmp_path):
    approval = run_live.load_approval(
        _write(tmp_path, _approval()))
    assert approval["model"] == "muse-spark-1.3"
    quote = run_live.quote_for(approval)
    assert quote["total_usd"] == pytest.approx(1.512)


def test_shipped_template_is_structurally_valid():
    template = json.loads(
        (LIVE / "APPROVAL-TEMPLATE.json").read_text(
            encoding="utf-8"))
    path = LIVE / "APPROVAL-TEMPLATE.json"
    approval = run_live.load_approval(path)
    assert approval["provider"] == "meta-model-api"
    assert template["spend_ceiling_usd"] == 25.0


def test_approval_missing_field_refused(tmp_path):
    bad = _approval()
    del bad["stop_conditions"]
    with pytest.raises(run_live.ApprovalError,
                       match="stop_conditions"):
        run_live.load_approval(_write(tmp_path, bad))


def test_approval_with_key_material_refused(tmp_path):
    bad = _approval()
    bad["notes"] = "key is MODEL_API_KEY=sk-test"
    with pytest.raises(run_live.ApprovalError,
                       match="must not contain API key"):
        run_live.load_approval(_write(tmp_path, bad))


@pytest.mark.parametrize("field,value", [
    ("spend_ceiling_usd", 0),
    ("spend_ceiling_usd", -5),
    ("max_episodes", 0),
    ("max_input_tokens_per_episode", 0),
    ("max_output_tokens_per_episode", -1),
    ("cached_fraction_assumed", 2.0),
    ("provider", "other-api"),
    ("model", "muse-spark-9.9"),
    ("model", "muse-spark-1.3-contributor"),
])
def test_approval_bad_values_refused(tmp_path, field, value):
    with pytest.raises((run_live.ApprovalError, cost.CostError)):
        run_live.load_approval(
            _write(tmp_path, _approval(**{field: value})))


def test_approval_not_json_or_missing(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text("{nope", encoding="utf-8")
    with pytest.raises(run_live.ApprovalError, match="not JSON"):
        run_live.load_approval(path)
    with pytest.raises(run_live.ApprovalError,
                       match="not readable"):
        run_live.load_approval(tmp_path / "absent.json")


def test_require_key_refuses_empty_env():
    with pytest.raises(run_live.ApprovalError,
                       match="BLOCKED"):
        run_live.require_key({})
    with pytest.raises(run_live.ApprovalError,
                       match="BLOCKED"):
        run_live.require_key({"MODEL_API_KEY": "  "})
    run_live.require_key({"MODEL_API_KEY": "x"})  # presence only


def test_tally_spend_sums_and_fails_closed():
    calls = [
        {"prompt_tokens": 1000, "completion_tokens": 500},
        {"prompt_tokens": 2000, "completion_tokens": 100,
         "cached_input_tokens": 2000},
    ]
    total = run_live.tally_spend("muse-spark-1.3", calls)
    assert total == pytest.approx(
        (1000 / 1e6 * 1.25) + (500 / 1e6 * 4.25)
        + (2000 / 1e6 * 0.15) + (100 / 1e6 * 4.25))
    with pytest.raises(cost.CostError):
        run_live.tally_spend(
            "muse-spark-1.3", [{"prompt_tokens": None,
                                "completion_tokens": 1}])


def test_main_estimate_only_needs_no_key(tmp_path, capsys,
                                         monkeypatch):
    monkeypatch.delenv("MODEL_API_KEY", raising=False)
    code = run_live.main(["--approval",
                          str(_write(tmp_path, _approval())),
                          "--estimate-only"])
    assert code == 0
    out = json.loads(capsys.readouterr().out)
    assert out["model"] == "muse-spark-1.3"
    assert out["quote_usd"]["total_usd"] == pytest.approx(1.512)


def test_main_execute_refused_without_key(tmp_path, capsys,
                                          monkeypatch):
    monkeypatch.delenv("MODEL_API_KEY", raising=False)
    code = run_live.main(["--approval",
                          str(_write(tmp_path, _approval())),
                          "--execute"])
    assert code == 1
    assert "BLOCKED" in capsys.readouterr().err


def test_main_rejects_bad_approval_and_bad_args(tmp_path, capsys):
    bad = _approval()
    del bad["model"]
    code = run_live.main(
        ["--approval", str(_write(tmp_path, bad)),
         "--estimate-only"])
    assert code == 1
    assert run_live.main([]) == 2
    code = run_live.main(
        ["--approval", str(_write(tmp_path, _approval()))])
    assert code == 2
