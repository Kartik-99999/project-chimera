"""Unit tests for netguard URL decisions (no browser)."""

from benchmarks.netguard import (
    NetworkPolicy,
    decide,
    episode_file_policy,
    episode_origin_policy,
)


def _file_policy(tmp_path):
    (tmp_path / "task").mkdir(exist_ok=True)
    (tmp_path / "task" / "index.html").write_text("x", encoding="utf-8")
    (tmp_path / "task" / "sub").mkdir(exist_ok=True)
    (tmp_path / "outside.txt").write_text("secret", encoding="utf-8")
    return episode_file_policy(str(tmp_path / "task")), tmp_path


def test_file_policy_allows_task_files(tmp_path):
    policy, root = _file_policy(tmp_path)
    assert decide(policy, (root / "task" / "index.html").as_uri(),
                  "GET") is None
    assert decide(policy, (root / "task" / "sub").as_uri(), "GET") is None


def test_file_policy_denies_escapes_and_methods(tmp_path):
    policy, root = _file_policy(tmp_path)
    assert decide(policy, (root / "outside.txt").as_uri(),
                  "GET") is not None
    # Dot segments resolve first: contained ones are harmless…
    assert decide(policy,
                  (root / "task" / "index.html").as_uri() + "/..",
                  "GET") is None
    # …escaping ones are denied.
    assert decide(policy,
                  (root / "task" / "sub").as_uri()
                  + "/../../outside.txt",
                  "GET") is not None
    assert decide(policy, (root / "task" / "index.html").as_uri(),
                  "POST") is not None
    assert decide(policy, "file:///etc/passwd", "GET") is not None


def test_origin_policy_exact_match_only():
    policy = episode_origin_policy("https://example.com:8443/a?b=c")
    assert policy is not None
    assert decide(policy, "https://example.com:8443/other",
                  "GET") is None
    assert decide(policy, "https://example.com:8443/other",
                  "DELETE") is not None
    assert decide(policy, "https://example.com/other",
                  "GET") is not None  # port differs
    assert decide(policy, "http://example.com:8443/other",
                  "GET") is not None  # scheme differs
    assert decide(policy, "https://evil.com/", "GET") is not None
    assert decide(policy, "https://example.com./x",
                  "GET") is not None  # trailing dot
    assert decide(policy, "https://user@example.com:8443/",
                  "GET") is not None  # userinfo
    # WebSockets are denied even to allowlisted origins: upgrades
    # bypass routing, so the mapping would be unenforceable.
    assert decide(policy, "wss://example.com:8443/ws",
                  "GET") is not None
    assert decide(policy, "ws://example.com:8443/ws",
                  "GET") is not None


def test_origin_policy_rejects_ambiguous_episodes():
    assert episode_origin_policy("file:///x") is None
    assert episode_origin_policy("https://user@h/") is None
    assert episode_origin_policy("notaurl") is None
    assert episode_origin_policy("") is None


def test_non_network_schemes_and_junk():
    policy = NetworkPolicy(name="t")
    assert decide(policy, "about:blank", "GET") is None
    assert decide(policy, "data:text/plain,x", "GET") is None
    assert decide(policy, "ftp://host/x", "GET") is not None
    assert decide(policy, "", "GET") is not None
    assert decide(policy, None, "GET") is not None
    assert decide(policy, "https://h/", None) is not None


def test_install_reports_unroutable_objects():
    from benchmarks import netguard

    assert netguard.install(object(), NetworkPolicy(name="t"),
                            lambda msg: None) is False


def test_service_worker_check_fails_closed():
    """G06/m9: a missing API means nothing to check (None), but an
    unreadable worker list on a real context is a violation."""
    from benchmarks import netguard

    assert netguard.service_worker_violation(object()) is None

    class _Broken:
        @property
        def service_workers(self):
            raise RuntimeError("CDP hiccup")

    verdict = netguard.service_worker_violation(_Broken())
    assert verdict is not None and "unreadable" in verdict

    class _Busy:
        service_workers = [object()]

    assert "1 service worker" in netguard.service_worker_violation(
        _Busy())
