"""G07: universal verification contract SDK.

Predicate vocabulary, observation binding, contract judging, plugin
trust, deterministic adapters, and the CLI — plus three genuinely
different end-to-end targets (filesystem, git, SQLite), all without
a model, a browser, or an API key.
"""

import hashlib
import json
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

from veritas import contracts as contracts_module
from veritas import observations as observations_module
from veritas import predicates as predicates_module
from veritas import trust as trust_module
from veritas.adapters import (browser_capture, db_query, fs_diff,
                              fs_scan, git_describe, http_capture)
from veritas.contracts import ContractError
from veritas.observations import ObservationError
from veritas.predicates import PredicateError

NOW = "2026-12-05T12:00:00.000Z"


def _obs(**over):
    base = {"id": "o1", "kind": "fs", "target": "t",
            "task": "task", "run_id": "r", "captured_at": NOW,
            "producer": "veritas-fs/1", "observed": True,
            "payload": {}}
    base.update(over)
    return base


def _wit(payload, **over):
    return {"o": _obs(payload=payload, **over)}


# -- predicates ------------------------------------------------------------


def test_predicate_ops_true_false_none():
    cases = [
        ({"op": "eq", "witness": "o", "path": "a",
          "value": 1}, {"a": 1}, True),
        ({"op": "eq", "witness": "o", "path": "a",
          "value": 1}, {"a": 2}, False),
        ({"op": "eq", "witness": "o", "path": "missing",
          "value": 1}, {}, None),
        ({"op": "eq", "witness": "o", "path": "a",
          "value": 1}, {"a": True}, False),  # bool is not int
        ({"op": "count", "witness": "o", "path": "items",
          "equals": 2}, {"items": [1, 2]}, True),
        ({"op": "count", "witness": "o", "path": "items",
          "equals": 2}, {"items": [1]}, False),
        ({"op": "count", "witness": "o", "path": "items",
          "equals": 2}, {"items": "ab"}, None),
        ({"op": "member", "witness": "o", "path": "tags",
          "value": "x"}, {"tags": ["x"]}, True),
        ({"op": "member", "witness": "o", "path": "tags",
          "value": "x"}, {"tags": ["y"]}, False),
        ({"op": "range", "witness": "o", "path": "t", "min": 0,
          "max": 10}, {"t": 5}, True),
        ({"op": "range", "witness": "o", "path": "t", "min": 0,
          "max": 10}, {"t": 50}, False),
        ({"op": "range", "witness": "o", "path": "t", "min": 0,
          "max": 10}, {"t": True}, None),  # bool is not numeric
        ({"op": "transition", "witness": "o", "path": "s",
          "from": "a", "to": "b"},
         {"s": {"before": "a", "after": "b"}}, True),
        ({"op": "transition", "witness": "o", "path": "s",
          "from": "a", "to": "b"},
         {"s": {"before": "a", "after": "c"}}, False),
        ({"op": "hash", "witness": "o", "path": "doc",
          "sha256": hashlib.sha256(b"hi").hexdigest()},
         {"doc": "hi"}, True),
        ({"op": "hash", "witness": "o", "path": "doc",
          "sha256": "0" * 64}, {"doc": "hi"}, False),
        ({"op": "provenance", "witness": "o",
          "producers": ["veritas-fs/1"]}, {}, True),
    ]
    for pred, payload, want in cases:
        predicates_module.validate_predicate(pred)
        got, detail = predicates_module.evaluate(
            pred, _wit(payload), {})
        assert got is want, (pred, got, detail)
        assert isinstance(detail, str) and detail


def test_predicate_input_refs_and_combinators():
    pred = {"op": "eq", "witness": "o", "path": "name",
            "value": {"input": "want"}}
    predicates_module.validate_predicate(pred)
    got, _ = predicates_module.evaluate(
        pred, _wit({"name": "x"}), {"want": "x"})
    assert got is True
    got, detail = predicates_module.evaluate(
        pred, _wit({"name": "x"}), {})
    assert got is None and "not provided" in detail
    conj = {"op": "all", "checks": [
        {"op": "eq", "witness": "o", "path": "a", "value": 1},
        {"op": "eq", "witness": "o", "path": "b", "value": 2}]}
    predicates_module.validate_predicate(conj)
    assert predicates_module.evaluate(
        conj, _wit({"a": 1, "b": 2}), {})[0] is True
    assert predicates_module.evaluate(
        conj, _wit({"a": 1}), {})[0] is None
    assert predicates_module.evaluate(
        conj, _wit({"a": 1, "b": 9}), {})[0] is False
    disj = {"op": "any", "checks": [
        {"op": "eq", "witness": "o", "path": "a", "value": 1},
        {"op": "eq", "witness": "o", "path": "b", "value": 2}]}
    assert predicates_module.evaluate(
        disj, _wit({"a": 9}), {})[0] is None
    assert predicates_module.evaluate(
        disj, _wit({"a": 9, "b": 8}), {})[0] is False


def test_malformed_predicates_rejected():
    bad = [
        "eq", [], {"op": "nope"}, {"op": "eq"},
        {"op": "eq", "witness": "", "path": "a", "value": 1},
        {"op": "count", "witness": "o", "path": "a",
         "equals": True},
        {"op": "count", "witness": "o", "path": "a",
         "equals": "2"},
        {"op": "range", "witness": "o", "path": "a", "min": 0},
        {"op": "hash", "witness": "o", "path": "a",
         "sha256": "xyz"},
        {"op": "provenance", "witness": "o", "producers": []},
        {"op": "all", "checks": []},
        {"op": "all", "checks": [{"op": "eq"}]},
    ]
    for pred in bad:
        with pytest.raises(PredicateError):
            predicates_module.validate_predicate(pred)
    huge = {"op": "all", "checks": [{"op": "eq", "witness": "o",
                                     "path": "a", "value": i}
                                    for i in range(300)]}
    with pytest.raises(PredicateError, match="too large"):
        predicates_module.validate_predicate(huge)


# -- observations ----------------------------------------------------------


def test_observation_validation():
    observations_module.validate_observation(_obs())
    with pytest.raises(ObservationError, match="missing keys"):
        observations_module.validate_observation({"id": "x"})
    bad = _obs()
    bad["observed"] = "yes"
    with pytest.raises(ObservationError, match="must be a bool"):
        observations_module.validate_observation(bad)
    inferred = _obs(observed=False)
    with pytest.raises(ObservationError, match="derived_from"):
        observations_module.validate_observation(inferred)
    inferred["derived_from"] = ["o0"]
    observations_module.validate_observation(inferred)
    bad_ts = _obs(captured_at="yesterday")
    with pytest.raises(ObservationError, match="not ISO"):
        observations_module.validate_observation(bad_ts)


# -- contracts -------------------------------------------------------------


def _contract(**over):
    base = {
        "name": "demo", "version": 1,
        "input": {"want": {"type": "str", "required": True}},
        "witnesses": [{"key": "page", "kind": "browser",
                       "target": "page"}],
        "predicates": [
            {"id": "title", "op": "eq", "witness": "page",
             "path": "title", "value": {"input": "want"}},
        ],
        "evidence": {},
    }
    base.update(over)
    return base


def test_contract_success_failure_abstain():
    verdict = contracts_module.judge(
        _contract(), [_obs(kind="browser", target="page",
                           payload={"title": "Hi"})],
        {"want": "Hi"}, run_id="r", task="task")
    assert verdict.status == "verified-success"
    assert verdict.all_satisfied is True
    verdict = contracts_module.judge(
        _contract(), [_obs(kind="browser", target="page",
                           payload={"title": "Bye"})],
        {"want": "Hi"}, run_id="r", task="task")
    assert verdict.status == "verified-failure"
    assert verdict.all_satisfied is False
    verdict = contracts_module.judge(
        _contract(), [], {"want": "Hi"}, run_id="r", task="task")
    assert verdict.status == "unavailable"
    assert verdict.all_satisfied is None
    assert "no bound observation" in verdict.checks[0].detail


def test_contract_binding_and_freshness():
    spec = _contract()
    foreign = _obs(kind="browser", target="page", run_id="other",
                   payload={"title": "Hi"})
    verdict = contracts_module.judge(
        spec, [foreign], {"want": "Hi"}, run_id="r", task="task")
    assert verdict.status == "unavailable"
    stale = _obs(kind="browser", target="page",
                 captured_at="2020-01-01T00:00:00Z",
                 payload={"title": "Hi"})
    spec = _contract(evidence={"max_age_s": 60})
    verdict = contracts_module.judge(
        spec, [stale], {"want": "Hi"}, run_id="r", task="task",
        now=1796500000.0)
    assert verdict.status == "unavailable"
    assert "stale" in verdict.unavailable_reason


def test_contract_strictness():
    with pytest.raises(ContractError, match="unknown keys"):
        contracts_module.validate_contract(
            _contract(surprise=1))
    with pytest.raises(ContractError, match="version"):
        contracts_module.validate_contract(_contract(version=99))
    with pytest.raises(ContractError, match="non-empty"):
        contracts_module.validate_contract(_contract(witnesses=[]))
    dup = _contract()
    dup["predicates"] = [dict(dup["predicates"][0]),
                         dict(dup["predicates"][0])]
    with pytest.raises(ContractError, match="unique"):
        contracts_module.validate_contract(dup)
    with pytest.raises(ContractError, match="unknown fields"):
        contracts_module.judge(_contract(), [], {"want": "Hi",
                                                 "extra": 1},
                               run_id="r", task="task")
    with pytest.raises(ContractError, match="required field"):
        contracts_module.judge(_contract(), [], {}, run_id="r",
                               task="task")
    with pytest.raises(ContractError, match="must be str"):
        contracts_module.judge(_contract(), [], {"want": 5},
                               run_id="r", task="task")
    assert contracts_module.register_contract(_contract()) == "demo"
    assert "demo" in contracts_module.registered_contracts()
    with pytest.raises(ContractError, match="different spec"):
        contracts_module.register_contract(
            _contract(predicates=[
                {"id": "other", "op": "eq", "witness": "page",
                 "path": "t", "value": 1}]))


# -- trust -----------------------------------------------------------------


def test_plugin_trust_tiers():
    from veritas.plugins import examples as reviewed

    assert trust_module.is_privileged_callable(
        reviewed.nonempty_text) is True
    trust_module.register_python_predicate(
        "nonempty-text", reviewed.nonempty_text)
    assert trust_module.get_python_predicate(
        "nonempty-text") is reviewed.nonempty_text

    def smuggled(payload, path):
        return True, "trust me"

    assert trust_module.is_privileged_callable(smuggled) is False
    with pytest.raises(trust_module.UntrustedPluginError,
                       match="untrusted"):
        trust_module.register_python_predicate("evil", smuggled)
    manifest = trust_module.validate_manifest({
        "name": "evil", "version": "1.0", "pin": "abc123",
        "capabilities": ["read"], "sandbox": "gvisor"})
    assert manifest["pin"] == "abc123"
    with pytest.raises(trust_module.UntrustedPluginError):
        trust_module.validate_manifest({"name": "evil"})
    with pytest.raises(trust_module.PluginIsolationError,
                       match="no isolation"):
        trust_module.refuse_untrusted_execution("evil")


# -- adapters --------------------------------------------------------------


def test_fs_adapter_scan_and_diff(tmp_path):
    root = tmp_path / "site"
    (root / "css").mkdir(parents=True)
    (root / "index.html").write_text("hi")
    (root / "css" / "a.css").write_text("x")
    before = fs_scan(root, task="t", run_id="r")
    assert before["payload"]["count"] == 2
    assert before["observed"] is True
    (root / "index.html").write_text("hi!")
    after = fs_scan(root, task="t", run_id="r")
    diff = fs_diff(before, after, task="t", run_id="r")
    assert diff["observed"] is False
    assert diff["derived_from"] == [before["id"], after["id"]]
    with pytest.raises(ValueError, match="not a directory"):
        fs_scan(tmp_path / "missing", task="t", run_id="r")


def test_fs_scan_ignores_symlinked_dirs_and_caps_bytes(tmp_path):
    """Symlink escapes are not descended; sizes are bounded (M6)."""
    root = tmp_path / "site"
    (root / "sub").mkdir(parents=True)
    (root / "sub" / "ok.txt").write_text("hi")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("s3cret")
    (root / "linkdir").symlink_to(outside, target_is_directory=True)
    (root / "linkfile").symlink_to(outside / "secret.txt")
    scanned = fs_scan(root, task="t", run_id="r")
    assert scanned["payload"]["names"] == ["sub/ok.txt"]
    (root / "big.bin").write_bytes(b"x" * 100)
    with pytest.raises(ValueError, match="max_file_bytes"):
        fs_scan(root, task="t", run_id="r", max_file_bytes=10)
    with pytest.raises(ValueError, match="max_total_bytes"):
        fs_scan(root, task="t", run_id="r", max_total_bytes=10)


def test_db_query_rejects_uri_breakout_paths(tmp_path):
    """?/#/NUL in the path never reach the SQLite URI (M5)."""
    from veritas.adapters import db_query

    db = tmp_path / "q.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE t (a INT)")
    conn.execute("INSERT INTO t VALUES (1)")
    conn.commit()
    conn.close()
    good = db_query(db, "SELECT a FROM t", task="t", run_id="r")
    assert good["payload"]["rows"] == [[1]]
    tricky = tmp_path / "q?mode=rw.db"
    tricky.write_bytes(db.read_bytes())
    with pytest.raises(ValueError, match=r"\?/#/NUL"):
        db_query(tricky, "SELECT a FROM t", task="t", run_id="r")
    pct = tmp_path / "q%2e.db"
    pct.write_bytes(db.read_bytes())
    # A literal % name still opens the intended file (read-only).
    assert db_query(pct, "SELECT a FROM t", task="t",
                    run_id="r")["payload"]["rows"] == [[1]]


def test_git_adapter_read_only(tmp_path):
    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", str(repo)], check=True,
                   timeout=60)
    subprocess.run(["git", "-C", str(repo), "config", "user.email",
                    "t@t"], check=True, timeout=60)
    subprocess.run(["git", "-C", str(repo), "config", "user.name",
                    "t"], check=True, timeout=60)
    (repo / "f.txt").write_text("v1")
    subprocess.run(["git", "-C", str(repo), "add", "."],
                   check=True, timeout=60)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "one"],
                   check=True, timeout=60)
    obs = git_describe(repo, task="t", run_id="r")
    assert len(obs["payload"]["sha"]) == 40
    assert obs["payload"]["files"] == ["f.txt"]
    assert obs["payload"]["subject"] == "one"
    with pytest.raises(ValueError, match="refusing rev"):
        git_describe(repo, "--upload-pack=x", task="t", run_id="r")
    with pytest.raises(ValueError, match="failed"):
        git_describe(repo, "no-such-ref", task="t", run_id="r")


def test_db_adapter_select_only_read_only(tmp_path):
    db = tmp_path / "quiz.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE scores (student TEXT, total INT)")
    conn.execute("INSERT INTO scores VALUES ('amy', 90)")
    conn.commit()
    conn.close()
    obs = db_query(db, "SELECT total FROM scores", task="t",
                   run_id="r")
    assert obs["payload"]["rows"] == [[90]]
    assert obs["payload"]["count"] == 1
    with pytest.raises(ValueError, match="SELECT"):
        db_query(db, "DROP TABLE scores", task="t", run_id="r")
    with pytest.raises(ValueError, match="SELECT"):
        db_query(db, "SELECT 1; SELECT 2", task="t", run_id="r")
    # Still exactly one row: nothing wrote, twice over (gate + ro).
    assert db_query(db, "SELECT COUNT(*) FROM scores", task="t",
                    run_id="r")["payload"]["rows"] == [[1]]
    with pytest.raises(ValueError, match="not a file"):
        db_query(tmp_path / "missing.db", "SELECT 1", task="t",
                 run_id="r")


def test_http_and_browser_adapters_pure():
    obs = http_capture({"status": 200, "headers": {"a": "b"},
                        "body": "hi"}, task="t", run_id="r",
                       target="https://x/api")
    assert obs["payload"]["body_sha256"] == \
        hashlib.sha256(b"hi").hexdigest()
    with pytest.raises(ValueError, match="text or bytes"):
        http_capture({"status": 200, "body": 123}, task="t",
                     run_id="r", target="x")
    obs = browser_capture({"url": "https://x/", "title": "X"},
                          task="t", run_id="r")
    assert obs["payload"]["title"] == "X"


# -- gate: three end-to-end targets, keyless --------------------------------


def test_e2e_filesystem_release(tmp_path):
    root = tmp_path / "rel"
    root.mkdir()
    (root / "app.js").write_text("console(1)")
    spec = {
        "name": "release", "version": 1, "input": {},
        "witnesses": [{"key": "tree", "kind": "fs",
                       "target": str(root)}],
        "predicates": [
            {"id": "count", "op": "count", "witness": "tree",
             "path": "names", "equals": 1},
            {"id": "member", "op": "member", "witness": "tree",
             "path": "names", "value": "app.js"},
        ],
        "evidence": {},
    }
    before = fs_scan(root, task="t", run_id="r")
    verdict = contracts_module.judge(
        spec, [before], {}, run_id="r", task="t")
    assert verdict.status == "verified-success"
    (root / "app.js").unlink()
    after = fs_scan(root, task="t", run_id="r")
    verdict = contracts_module.judge(
        spec, [after], {}, run_id="r", task="t")
    assert verdict.status == "verified-failure"
    verdict = contracts_module.judge(
        spec, [], {}, run_id="r", task="t")
    assert verdict.status == "unavailable"
    # Before/after over the derived diff observation: the tree
    # went from one file to none.
    diff = fs_diff(before, after, task="t", run_id="r")
    tspec = {
        "name": "shrank", "version": 1, "input": {},
        "witnesses": [{"key": "d", "kind": "fs-diff",
                       "target": diff["target"]}],
        "predicates": [
            {"id": "was-one", "op": "eq", "witness": "d",
             "path": "before.count", "value": 1},
            {"id": "now-none", "op": "eq", "witness": "d",
             "path": "after.count", "value": 0},
            {"id": "lost-app", "op": "transition",
             "witness": "d", "path": "names",
             "from": ["app.js"], "to": []},
        ],
        "evidence": {},
    }
    tverdict = contracts_module.judge(
        tspec, [diff], {}, run_id="r", task="t")
    assert tverdict.status == "verified-success"
    assert [c.check_id for c in tverdict.checks] == [
        "was-one", "now-none", "lost-app"]


def test_e2e_git_commit_pinned(tmp_path):
    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", str(repo)], check=True,
                   timeout=60)
    subprocess.run(["git", "-C", str(repo), "config", "user.email",
                    "t@t"], check=True, timeout=60)
    subprocess.run(["git", "-C", str(repo), "config", "user.name",
                    "t"], check=True, timeout=60)
    (repo / "f.txt").write_text("v1")
    subprocess.run(["git", "-C", str(repo), "add", "."],
                   check=True, timeout=60)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "one"],
                   check=True, timeout=60)
    sha = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"],
        capture_output=True, text=True, check=True,
        timeout=60).stdout.strip()
    target = f"{repo}@{sha[:12]}"
    spec = {
        "name": "pinned", "version": 1,
        "input": {"sha": {"type": "str", "required": True}},
        "witnesses": [{"key": "commit", "kind": "git",
                       "target": target}],
        "predicates": [
            {"id": "sha", "op": "eq", "witness": "commit",
             "path": "sha", "value": {"input": "sha"}},
            {"id": "file", "op": "member", "witness": "commit",
             "path": "files", "value": "f.txt"},
        ],
        "evidence": {},
    }
    obs = git_describe(repo, task="t", run_id="r")
    verdict = contracts_module.judge(
        spec, [obs], {"sha": sha}, run_id="r", task="t")
    assert verdict.status == "verified-success"
    verdict = contracts_module.judge(
        spec, [obs], {"sha": "0" * 40}, run_id="r", task="t")
    assert verdict.status == "verified-failure"
    verdict = contracts_module.judge(
        spec, [], {"sha": sha}, run_id="r", task="t")
    assert verdict.status == "unavailable"


def test_e2e_sqlite_quiz_grade(tmp_path):
    db = tmp_path / "quiz.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE scores (student TEXT, total INT)")
    conn.execute("INSERT INTO scores VALUES ('amy', 90)")
    conn.commit()
    conn.close()
    spec = {
        "name": "grade", "version": 1,
        "input": {"pass_mark": {"type": "int", "required": True}},
        "witnesses": [{"key": "scores", "kind": "db",
                       "target": str(db)}],
        "predicates": [
            {"id": "passed", "op": "range", "witness": "scores",
             "path": "rows.0.1", "min": {"input": "pass_mark"},
             "max": 100},
            {"id": "one-row", "op": "count", "witness": "scores",
             "path": "rows", "equals": 1},
        ],
        "evidence": {},
    }
    obs = db_query(db, "SELECT student, total FROM scores",
                   task="t", run_id="r")
    verdict = contracts_module.judge(
        spec, [obs], {"pass_mark": 60}, run_id="r", task="t")
    assert verdict.status == "verified-success"
    verdict = contracts_module.judge(
        spec, [obs], {"pass_mark": 95}, run_id="r", task="t")
    assert verdict.status == "verified-failure"
    verdict = contracts_module.judge(
        spec, [], {"pass_mark": 60}, run_id="r", task="t")
    assert verdict.status == "unavailable"


# -- worked example + CLI ----------------------------------------------------


def _example_contract():
    root = Path(__file__).resolve().parent.parent / "veritas" \
        / "examples" / "quiz-grade"
    return json.loads((root / "contract.json").read_text())


def test_worked_example_register_verify_reject_abstain(tmp_path):
    spec = _example_contract()
    assert contracts_module.register_contract(spec) == "quiz-grade"
    db = tmp_path / "quiz.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE scores (student TEXT, total INT)")
    conn.execute("INSERT INTO scores VALUES ('amy', 90)")
    conn.commit()
    conn.close()
    obs = db_query(db, "SELECT total FROM scores", task="grade",
                   run_id="r", target="quiz.db")
    good = contracts_module.judge(
        spec, [obs], {"student": "amy", "pass_mark": 60},
        run_id="r", task="grade")
    assert good.status == "verified-success"
    bad = contracts_module.judge(
        spec, [obs], {"student": "amy", "pass_mark": 95},
        run_id="r", task="grade")
    assert bad.status == "verified-failure"
    missing = contracts_module.judge(
        spec, [], {"student": "amy"}, run_id="r", task="grade")
    assert missing.status == "unavailable"


def test_cli_exit_codes(tmp_path):
    spec = _example_contract()
    contract_path = tmp_path / "c.json"
    contract_path.write_text(json.dumps(spec))
    # Fresh capture: a fixed timestamp would age past the
    # contract's max_age_s and fail as stale (a time bomb, not
    # a verdict test).
    fresh = datetime.now(timezone.utc).isoformat()
    obs = {"id": "o", "kind": "db", "target": "quiz.db",
           "task": "t", "run_id": "r", "captured_at": fresh,
           "producer": "veritas-db/1", "observed": True,
           "payload": {"rows": [[90]]}}
    obs_path = tmp_path / "o.json"
    obs_path.write_text(json.dumps([obs]))
    base = [sys.executable, "-m", "veritas", "verify",
            "--contract", str(contract_path),
            "--observations", str(obs_path),
            "--run", "r", "--task", "t"]
    good_input = tmp_path / "good.json"
    good_input.write_text(json.dumps({"student": "amy",
                                      "pass_mark": 60}))
    done = subprocess.run(base + ["--input", str(good_input)],
                          capture_output=True, text=True,
                          timeout=120, cwd=".")
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["status"] == "verified-success"
    bad_input = tmp_path / "bad.json"
    bad_input.write_text(json.dumps({"student": "amy",
                                     "pass_mark": 95}))
    done = subprocess.run(base + ["--input", str(bad_input)],
                          capture_output=True, text=True,
                          timeout=120, cwd=".")
    assert done.returncode == 1, done.stderr
    empty_obs = tmp_path / "e.json"
    empty_obs.write_text("[]")
    done = subprocess.run(
        [sys.executable, "-m", "veritas", "verify", "--contract",
         str(contract_path), "--observations", str(empty_obs),
         "--run", "r", "--task", "t", "--input", str(good_input)],
        capture_output=True, text=True, timeout=120, cwd=".")
    assert done.returncode == 2, done.stderr
    done = subprocess.run(
        [sys.executable, "-m", "veritas", "verify"],
        capture_output=True, text=True, timeout=60, cwd=".")
    assert done.returncode == 3
    done = subprocess.run(
        [sys.executable, "-m", "veritas", "version"],
        capture_output=True, text=True, timeout=60, cwd=".")
    assert done.returncode == 0
    assert json.loads(done.stdout) == {"veritas": 1}
