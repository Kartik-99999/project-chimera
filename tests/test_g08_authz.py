"""G08: authorization gateway — policy, approvals, capabilities.

Unit tests prove the gateway mechanics (denial, scope, substitution,
expiry, revocation, replay); integration tests prove ENFORCEMENT
(sensitive submits refused without a token, admitted with one) at
both the executor and HTTP layers.
"""

import time
import urllib.error
import urllib.request
import json

import pytest

from guard import authz as authz_module
from guard.authz import AuthorizationGateway


def _gateway(**kwargs):
    return AuthorizationGateway(**kwargs)


# -- policy ----------------------------------------------------------------


def test_policy_defaults_deny_unknown():
    gw = _gateway()
    assert gw.decide("run.local", {}).effect == "allow"
    assert gw.decide(
        "run.profile", {"task": "w"}).effect == "require-approval"
    assert gw.decide("run.external", {}).effect == "require-approval"
    assert gw.decide("nuke", {}).effect == "deny"
    assert gw.decide("", {}).effect == "deny"
    assert gw.decide("run.local", "nope").effect == "deny"


def test_scope_patterns():
    deny_default = (authz_module.PolicyRule(
        action="*", scope={}, effect="deny"),)
    rules = (authz_module.PolicyRule(
        action="run.local", scope={"task": "w"},
        effect="allow"),) + deny_default
    gw = AuthorizationGateway(rules=rules)
    assert gw.decide("run.local", {"task": "w"}).effect == "allow"
    assert gw.decide("run.local", {"task": "other"}).effect == "deny"
    # "*" is a whole-value wildcard, not a glob: "demo-*" matches
    # only the literal task "demo-*".
    rules = (authz_module.PolicyRule(
        action="run.local", scope={"task": "demo-*"},
        effect="allow"),) + deny_default
    gw = AuthorizationGateway(rules=rules)
    assert gw.decide("run.local", {"task": "demo-a"}).effect == \
        "deny"


def test_wildcard_scope_rule():
    rules = (authz_module.PolicyRule(
        action="run.local", scope={"task": "*"}, effect="allow"),
        authz_module.PolicyRule(
            action="*", scope={}, effect="deny"),)
    gw = AuthorizationGateway(rules=rules)
    assert gw.decide("run.local", {"task": "anything"}).effect == \
        "allow"
    assert gw.decide("other", {}).effect == "deny"


# -- approvals --------------------------------------------------------------

def test_approval_lifecycle_and_replay():
    gw = _gateway()
    rid = gw.request_approval("run.profile", {"task": "w"},
                              {"project_name": "A"})
    assert rid.startswith("apr-")
    assert [r["id"] for r in gw.pending_requests()] == [rid]
    token = gw.approve(rid)
    assert token.startswith("cap-")
    assert gw.pending_requests() == []
    # Double approval (replay) fails: the request is consumed.
    with pytest.raises(authz_module.ApprovalNotFoundError):
        gw.approve(rid)
    with pytest.raises(authz_module.ApprovalNotFoundError):
        gw.approve("apr-nope")


def test_approval_refusals():
    gw = _gateway()
    with pytest.raises(authz_module.ApprovalDeniedError):
        gw.request_approval("nuke", {}, {})
    with pytest.raises(authz_module.AuthzError, match="needs no approval"):
        gw.request_approval("run.local", {}, {})
    with pytest.raises(authz_module.AuthzError):
        gw.request_approval("run.profile", "nope", {})
    with pytest.raises(authz_module.AuthzError):
        gw.request_approval("run.profile", {}, {"x": object()})
    rid = gw.request_approval("run.profile", {"task": "w"}, {})
    with pytest.raises(authz_module.AuthzError):
        gw.approve(rid, max_uses=0)


def test_approval_expiry():
    gw = _gateway(approval_ttl_s=0.05)
    rid = gw.request_approval("run.profile", {"task": "w"}, {})
    time.sleep(0.1)
    assert gw.pending_requests() == []
    with pytest.raises(authz_module.ApprovalNotFoundError):
        gw.approve(rid)


# -- capabilities ------------------------------------------------------------


def _token(gw, action="run.profile", scope=None, params=None,
           **kwargs):
    rid = gw.request_approval(action, scope or {"task": "w"},
                              params or {"a": 1})
    return gw.approve(rid, **kwargs)


def test_authorize_happy_path_and_replay():
    gw = _gateway()
    token = _token(gw)
    gw.authorize(token, "run.profile", {"task": "w"}, {"a": 1})
    # Single-use: the replay is refused.
    with pytest.raises(authz_module.CapabilityError):
        gw.authorize(token, "run.profile", {"task": "w"}, {"a": 1})


def test_authorize_multi_use():
    gw = _gateway()
    token = _token(gw, max_uses=2)
    gw.authorize(token, "run.profile", {"task": "w"}, {"a": 1})
    gw.authorize(token, "run.profile", {"task": "w"}, {"a": 1})
    with pytest.raises(authz_module.CapabilityError):
        gw.authorize(token, "run.profile", {"task": "w"}, {"a": 1})


def test_authorize_scope_mismatch():
    gw = _gateway()
    token = _token(gw, scope={"task": "a"})
    with pytest.raises(authz_module.CapabilityError):
        gw.authorize(token, "run.profile", {"task": "b"}, {"a": 1})
    # A wildcard-scoped token serves any task.
    token = _token(gw, scope={"task": "*"})
    gw.authorize(token, "run.profile", {"task": "zzz"}, {"a": 1})


def test_authorize_parameter_substitution():
    gw = _gateway()
    token = _token(gw, params={"a": 1})
    with pytest.raises(authz_module.CapabilityError):
        gw.authorize(token, "run.profile", {"task": "w"}, {"a": 2})
    token = _token(gw, params={"a": 1})
    with pytest.raises(authz_module.CapabilityError):
        gw.authorize(token, "run.profile", {"task": "w"},
                      {"a": 1, "b": 2})
    token = _token(gw, params={"a": 1})
    with pytest.raises(authz_module.CapabilityError):
        gw.authorize(token, "run.profile", {"task": "w"}, {})
    token = _token(gw, params={"a": 1})
    with pytest.raises(authz_module.CapabilityError):
        gw.authorize(token, "run.local", {"task": "w"}, {"a": 1})


def test_authorize_expiry_and_revoke():
    gw = _gateway(capability_ttl_s=0.05)
    token = _token(gw)
    time.sleep(0.1)
    with pytest.raises(authz_module.CapabilityError):
        gw.authorize(token, "run.profile", {"task": "w"}, {"a": 1})
    gw = _gateway()
    token = _token(gw)
    assert gw.revoke(token) is True
    assert gw.revoke(token) is False
    assert gw.revoke("cap-nope") is False
    with pytest.raises(authz_module.CapabilityError):
        gw.authorize(token, "run.profile", {"task": "w"}, {"a": 1})
    with pytest.raises(authz_module.CapabilityError):
        gw.authorize("cap-nope", "run.profile", {"task": "w"},
                     {"a": 1})
    with pytest.raises(authz_module.CapabilityError):
        gw.authorize(None, "run.profile", {"task": "w"}, {"a": 1})


def test_rejections_leak_nothing():
    gw = _gateway()
    token = _token(gw)
    try:
        gw.authorize(token, "run.profile", {"task": "w"}, {"a": 2})
    except authz_module.CapabilityError as exc:
        assert token not in str(exc)
        assert str(exc) == "capability rejected"
    else:
        raise AssertionError("should have refused")


def test_authorize_malformed_scope_fails_closed():
    # M4-G01/L1: a non-mapping scope must raise CapabilityError, not
    # leak an AttributeError (500-shape) from the scope matcher —
    # even when the capability pattern is non-empty.
    gw = _gateway()
    token = _token(gw, scope={"task": "w"})
    with pytest.raises(authz_module.CapabilityError):
        gw.authorize(token, "run.profile", ["not-a-mapping"],
                     {"a": 1})
    with pytest.raises(authz_module.CapabilityError):
        gw.authorize(token, "run.profile", None, {"a": 1})


# -- executor enforcement -----------------------------------------------------


def _executor(tmp_path, **kwargs):
    from tests.test_workbench_executor import (
        _fake_baseline_factory, _fake_chimera_factory)
    from workbench.executor import Executor
    from workbench.store import Store

    store = Store(tmp_path / "w.db")
    kwargs.setdefault("chimera_factory", _fake_chimera_factory)
    kwargs.setdefault("baseline_factory", _fake_baseline_factory)
    return store, Executor(store, tmp_path / "wb", **kwargs)


def test_profile_submit_needs_approval(tmp_path):
    from workbench import sessions as sessions_module

    store, ex = _executor(tmp_path)
    try:
        params = {"query": "q"}
        with pytest.raises(authz_module.ApprovalRequiredError):
            ex.submit("stackoverflow-search", "chimera", params,
                      profile="me", confirm_profile=True)
        rid = ex.authz.request_approval(
            "run.profile",
            {"task": "stackoverflow-search", "profile": "me"},
            params)
        token = ex.authz.approve(rid)
        # With a token the call passes the gate: it now fails
        # LATER, on the missing profile (no browser here), which
        # proves enforcement admitted it.
        with pytest.raises(sessions_module.ProfileMissingError):
            ex.submit("stackoverflow-search", "chimera", params,
                      profile="me", confirm_profile=True,
                      approval=token)
    finally:
        store.close()


def test_profile_params_bound(tmp_path):
    store, ex = _executor(tmp_path)
    try:
        params = {"project_name": "A", "scenario": "normal"}
        rid = ex.authz.request_approval(
            "run.profile",
            {"task": "create-project", "profile": "me"}, params)
        token = ex.authz.approve(rid)
        with pytest.raises(authz_module.CapabilityError):
            ex.submit("create-project", "chimera",
                      {"project_name": "B", "scenario": "normal"},
                      profile="me", confirm_profile=True,
                      approval=token)
    finally:
        store.close()


def test_local_runs_need_nothing(tmp_path, monkeypatch):
    from tests.test_g02_bounds import _ok_project
    from tests.test_workbench_executor import _wait_terminal

    monkeypatch.setattr("workbench.executor.create_project",
                        _ok_project)
    store, ex = _executor(tmp_path)
    try:
        exec_id = ex.submit(
            "create-project", "chimera",
            {"project_name": "A", "scenario": "normal"})
        assert _wait_terminal(store, exec_id)["status"] == \
            "succeeded"
    finally:
        store.close()


def test_external_studio_needs_approval(tmp_path):
    from tests.test_studio import (FakeStudioPage, _baseline_factory,
                                   _chimera_factory)
    from workbench import studio as studio_module
    from workbench.executor import Executor
    from workbench.store import Store

    store = Store(tmp_path / "w.db")
    try:
        wid = store.create_studio_workflow(
            {"name": "Ext", "environment": "saucedemo",
             "env_params": {}})
        store.save_studio_version(wid, {
            "name": "Ext", "environment": "saucedemo",
            "env_params": {}, "variables": [],
            "steps": [{"key": "go", "type": "navigate",
                       "label": "Open",
                       "url": "https://www.saucedemo.com/"}]})
        ex = Executor(
            store, tmp_path / "wb",
            chimera_factory=_chimera_factory(FakeStudioPage()),
            baseline_factory=_baseline_factory(FakeStudioPage()))
        with pytest.raises(authz_module.ApprovalRequiredError):
            ex.submit(f"studio:{wid}", "chimera", {"variables": {}})
        variables = {}
        rid = ex.authz.request_approval(
            "run.external", {"task": f"studio:{wid}"},
            studio_module.approval_params(variables, 1))
        token = ex.authz.approve(rid)
        exec_id = ex.submit(f"studio:{wid}", "chimera",
                            {"variables": variables},
                            approval=token)
        assert isinstance(exec_id, str)
    finally:
        store.close()


# -- HTTP end to end -------------------------------------------------------------


def _http(base, method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json"} if data else {}
    req = urllib.request.Request(base + path, data=data,
                                 headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode())


def test_http_approval_flow(tmp_path):
    import threading

    from tests.test_studio import (FakeStudioPage, _baseline_factory,
                                   _chimera_factory)
    from workbench import studio as studio_module
    from workbench.executor import Executor
    from workbench.server import WorkbenchState, create_server
    from workbench.store import Store

    store = Store(tmp_path / "w.db")
    try:
        wid = store.create_studio_workflow(
            {"name": "Ext", "environment": "saucedemo",
             "env_params": {}})
        store.save_studio_version(wid, {
            "name": "Ext", "environment": "saucedemo",
            "env_params": {}, "variables": [],
            "steps": [{"key": "go", "type": "navigate",
                       "label": "Open",
                       "url": "https://www.saucedemo.com/"}]})
        ex = Executor(
            store, tmp_path / "wb",
            chimera_factory=_chimera_factory(FakeStudioPage()),
            baseline_factory=_baseline_factory(FakeStudioPage()))
        state = WorkbenchState(tmp_path, store=store, executor=ex)
        httpd = create_server(tmp_path, 0, state,
                              static_dir=tmp_path)
        thread = threading.Thread(target=httpd.serve_forever,
                                  daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{httpd.server_address[1]}"
        try:
            variables = {}
            bound = studio_module.approval_params(variables, 1)
            scope = {"task": f"studio:{wid}"}
            body = {"workflow_id": f"studio:{wid}",
                    "driver": "chimera",
                    "params": {"variables": variables}}
            # Bypass attempt: sensitive submit without a token.
            status, payload = _http(
                base, "POST", "/api/workbench/executions", body)
            assert status == 403
            assert "approval" in payload["error"]
            # Request + review + approve.
            status, req = _http(
                base, "POST", "/api/workbench/approvals",
                {"action": "run.external", "scope": scope,
                 "params": bound})
            assert status == 201
            status, pending = _http(
                base, "GET", "/api/workbench/approvals")
            assert status == 200
            assert [r["id"] for r in pending["approvals"]] == [
                req["id"]]
            status, grant = _http(
                base, "POST",
                f"/api/workbench/approvals/{req['id']}/approve",
                {})
            assert status == 200
            # Replay the approval: single-approve refuses.
            status, _ = _http(
                base, "POST",
                f"/api/workbench/approvals/{req['id']}/approve",
                {})
            assert status == 404
            # Authorized submit works exactly once.
            body["approval"] = grant["token"]
            status, created = _http(
                base, "POST", "/api/workbench/executions", body)
            assert status == 201, created
            status, _ = _http(
                base, "POST", "/api/workbench/executions", body)
            assert status == 403
            # Revocation path.
            status, req2 = _http(
                base, "POST", "/api/workbench/approvals",
                {"action": "run.external", "scope": scope,
                 "params": bound})
            status, grant2 = _http(
                base, "POST",
                f"/api/workbench/approvals/{req2['id']}/approve",
                {})
            status, revoked = _http(
                base, "POST", "/api/workbench/capabilities/revoke",
                {"token": grant2["token"]})
            assert status == 200 and revoked == {"revoked": True}
            body["approval"] = grant2["token"]
            status, _ = _http(
                base, "POST", "/api/workbench/executions", body)
            assert status == 403
            # And the admitted run actually ran.
            from tests.test_workbench_executor import _wait_terminal
            record = _wait_terminal(store, created["id"])
            assert record["status"] in ("succeeded", "failed")
        finally:
            httpd.shutdown()
            httpd.server_close()
    finally:
        store.close()
