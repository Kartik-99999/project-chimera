"""G24: claim ledger, checks, explorer, and their wiring.

The ledger holds structured research claims; checks flag
inconsistencies (never certifying truth automatically); the
explorer traces each claim to raw evidence. Seed claims cover the
gate directly: a real experiment claim traced to raw evidence +
executable recomputation, known false/mismatched examples
flagged, and an unsupported semantic claim left unverified.
"""

# ruff: noqa: F811 — `server` is the imported live-server fixture;
# test parameters intentionally reuse its name for injection.
import json
import subprocess
import sys
from pathlib import Path

import pytest

from lab import checks as checks_module
from lab import explorer as explorer_module
from lab.ledger import STATUSES, TYPES, Ledger, validate_claim
from tests.test_workbench_server import server  # noqa: F401

ROOT = Path(__file__).resolve().parent.parent


def _claim(**over):
    base = {
        "id": "t1", "text": "Something holds.",
        "type": "software-behavior", "source": "code",
        "support": [], "method": "inspection", "artifacts": [],
        "provenance": {}, "limitations": "",
        "status": "UNVERIFIED",
    }
    base.update(over)
    return base


# -- validation --------------------------------------------------------


def test_validate_claim_accepts_minimal():
    claim = validate_claim(_claim())
    assert claim.id == "t1"
    assert claim.example is False
    assert claim.recompute is None


@pytest.mark.parametrize("key,value", [
    ("type", "opinion"), ("status", "TRUE"),
    ("id", "  "), ("text", ""),
    ("support", ["ok", 7]), ("artifacts", "x"),
    ("provenance", {"k": 1}),
    ("recompute", {"script": "x.py", "args": [],
                   "expect": {}, "zzz": 1}),
])
def test_validate_claim_rejects(key, value):
    with pytest.raises(ValueError):
        validate_claim(_claim(**{key: value}))


def test_validate_claim_rejects_unknown_and_missing():
    bad = _claim()
    bad["zzz"] = 1
    with pytest.raises(ValueError):
        validate_claim(bad)
    bad = _claim()
    del bad["method"]
    with pytest.raises(ValueError):
        validate_claim(bad)


# -- ledger ------------------------------------------------------------


@pytest.fixture()
def ledger(tmp_path):
    return Ledger(tmp_path / "lab" / "claims.json")


def test_register_is_unverified_only_and_unique(ledger):
    ledger.register(_claim(id="a"))
    with pytest.raises(ValueError):
        ledger.register(_claim(id="a"))
    with pytest.raises(ValueError):
        ledger.register(_claim(id="b", status="SUPPORTED"))
    assert [c.id for c in ledger.list()] == ["a"]
    assert ledger.list(status="SUPPORTED") == []
    assert ledger.list(claim_type="software-behavior")[0].id == "a"


def test_set_status_records_detail(ledger):
    ledger.register(_claim(id="a"))
    updated = ledger.set_status("a", "PARTIAL", "gap found")
    assert updated.status == "PARTIAL"
    assert updated.detail == "gap found"
    with pytest.raises(KeyError):
        ledger.set_status("missing", "PARTIAL", "x")
    with pytest.raises(ValueError):
        ledger.set_status("a", "TRUE", "x")


def test_ledger_roundtrips_through_disk(tmp_path):
    path = tmp_path / "claims.json"
    first = Ledger(path)
    first.register(_claim(id="a"))
    second = Ledger(path)
    assert second.get("a").text == "Something holds."


def test_ledger_concurrent_registers_keep_all(tmp_path):
    # F2: threaded writers must neither corrupt the file nor drop
    # claims (lock + atomic tmp+rename saves).
    import threading

    ledger = Ledger(tmp_path / "claims.json")
    errors = []

    def worker(n):
        try:
            for i in range(5):
                ledger.register(_claim(id=f"w{n}-{i}"))
        except Exception as exc:  # noqa: BLE001 — collected
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(n,))
               for n in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert not errors
    assert len(ledger.list()) == 20
    # The file on disk parses and holds every claim.
    reread = Ledger(tmp_path / "claims.json")
    assert len(reread.list()) == 20
    assert not list((tmp_path).glob(".claims.*.tmp"))


# -- seed --------------------------------------------------------------


def test_seed_validates_with_expected_mix():
    seeds = json.loads(
        (ROOT / "lab" / "seed_claims.json").read_text(
            encoding="utf-8"))
    assert len(seeds) == 11
    by_status: dict = {}
    for record in seeds:
        claim = validate_claim(record)
        by_status.setdefault(claim.status, []).append(claim.id)
    assert sorted(by_status["SUPPORTED"]) == [
        "arena-h1-precision", "arena-h3-mcnemar",
        "browsergym-license", "repro-pilot-match",
        "store-list-events-locked", "va-precision-rerun"]
    assert len(by_status["CONTRADICTED"]) == 3
    assert all(validate_claim(r).example
               for r in seeds
               if validate_claim(r).id in by_status["CONTRADICTED"])
    assert sorted(by_status["UNVERIFIED"]) == [
        "vague-literature", "verifier-eliminates-all"]
    for record in seeds:
        assert validate_claim(record).type in TYPES
        assert validate_claim(record).status in STATUSES


def test_seed_supported_claims_verify_clean():
    seeds = json.loads(
        (ROOT / "lab" / "seed_claims.json").read_text(
            encoding="utf-8"))
    for record in seeds:
        claim = validate_claim(record)
        if claim.example or claim.status != "SUPPORTED":
            continue
        findings = checks_module.verify_claim(claim, ROOT)
        assert findings == [], (claim.id, findings)


def test_seed_examples_raise_their_findings():
    seeds = {validate_claim(r).id: validate_claim(r)
             for r in json.loads(
                 (ROOT / "lab" / "seed_claims.json").read_text(
                     encoding="utf-8"))}
    assert {f["code"] for f in checks_module.verify_claim(
        seeds["example-episode-count"], ROOT)} == {
            "denominator-unmatched"}
    assert {f["code"] for f in checks_module.verify_claim(
        seeds["example-revision"], ROOT)} == {"revision-mismatch"}
    assert {f["code"] for f in checks_module.verify_claim(
        seeds["example-failing-log"], ROOT)} == {
            "report-log-disagree"}
    assert {f["code"] for f in checks_module.verify_claim(
        seeds["vague-literature"], ROOT)} == {
            "citation-insufficient"}
    assert {f["code"] for f in checks_module.verify_claim(
        seeds["verifier-eliminates-all"], ROOT)} == {
            "unsupported-certainty"}


# -- checks ------------------------------------------------------------


def test_check_artifacts_escape_and_missing():
    claim = validate_claim(_claim(
        id="a", support=["../escape.txt"],
        artifacts=["lab/nope-missing.json"]))
    codes = {f["code"] for f in checks_module.verify_claim(
        claim, ROOT)}
    assert {"artifact-escape", "artifact-missing"} <= codes


def test_check_recompute_forbids_unlisted():
    claim = validate_claim(_claim(
        id="a",
        recompute={"script": "evil.py", "args": [], "expect": {}}))
    codes = {f["code"] for f in
             checks_module.check_recompute(claim, ROOT)}
    assert codes == ["recompute-forbidden"] or \
        set(codes) == {"recompute-forbidden"}
    claim = validate_claim(_claim(
        id="a", recompute={
            "script": "arena/analysis.py", "args": ["--evil"],
            "expect": {}}))
    codes = {f["code"] for f in
             checks_module.check_recompute(claim, ROOT)}
    assert codes == ["recompute-forbidden"] or \
        set(codes) == {"recompute-forbidden"}


def test_suggest_status_downgrades_only():
    claim = validate_claim(_claim(id="a", status="SUPPORTED"))
    assert checks_module.suggest_status(claim, []) is None
    assert checks_module.suggest_status(
        claim, [{"code": "revision-mismatch", "detail": "x"}]) == \
        "CONTRADICTED"
    assert checks_module.suggest_status(
        claim, [{"code": "citation-insufficient", "detail": "x"}]) == \
        "PARTIAL"
    example = validate_claim(_claim(
        id="e", status="CONTRADICTED", example=True))
    assert checks_module.suggest_status(
        example, [{"code": "revision-mismatch",
                   "detail": "x"}]) is None


def test_installed_mirror_matches_sources_byte_identical():
    # F3: every mirror file must equal its experiments/ source.
    import hashlib

    mirror_base = ROOT / "lab" / "data"
    assert mirror_base.is_dir()
    count = 0
    for mirrored in sorted(mirror_base.rglob("*")):
        if not mirrored.is_file():
            continue
        relative = mirrored.relative_to(mirror_base)
        source = ROOT / relative
        assert source.is_file(), relative
        assert hashlib.sha256(mirrored.read_bytes()).hexdigest() == \
            hashlib.sha256(source.read_bytes()).hexdigest(), relative
        count += 1
    assert count >= 10


def test_checks_fall_back_to_installed_mirror(tmp_path):
    # F3: with no experiments tree at root (installed layout),
    # verification resolves through the shipped mirror.
    seeds = {validate_claim(r).id: validate_claim(r)
             for r in json.loads(
                 (ROOT / "lab" / "seed_claims.json").read_text(
                     encoding="utf-8"))}
    for claim_id in ("arena-h1-precision", "va-precision-rerun",
                     "repro-pilot-match"):
        findings = checks_module.verify_claim(
            seeds[claim_id], tmp_path)
        assert findings == [], (claim_id, findings)


def test_escape_and_absolute_paths_never_read(tmp_path):
    # F6: containment applies to every check that opens files.
    outside = tmp_path / "outside.json"
    outside.write_text('{"code_revision": "zzz"}')
    claim = validate_claim(_claim(
        id="x", type="experimental-data",
        support=["../escape.json", str(outside)],
        artifacts=["../escape.json", str(outside)],
        provenance={"revision": "zzz"}))
    codes = {f["code"] for f in checks_module.verify_claim(
        claim, ROOT)}
    assert "artifact-escape" in codes
    # The revision check must not match the outside file's content.
    assert "revision-mismatch" in codes


# -- explorer ----------------------------------------------------------


def test_explorer_traces_claim_to_raw_evidence():
    seeds = {c.id: c for c in
             [validate_claim(r) for r in json.loads(
                 (ROOT / "lab" / "seed_claims.json").read_text(
                     encoding="utf-8"))]}
    chain = explorer_module.build_chain(seeds["arena-h1-precision"],
                                        ROOT)
    assert chain["trail_end"] == "complete"
    assert chain["findings"] == []
    locations = [n["location"] for n in chain["nodes"]]
    assert any(loc.endswith("run.json") for loc in locations)
    run_node = next(n for n in chain["nodes"]
                    if n["location"].endswith("run.json"))
    assert run_node["kind"] == "file"
    assert "episodes" in (run_node.get("json_keys") or [])


def test_explorer_names_where_trails_end():
    missing = validate_claim(_claim(
        id="m", support=["lab/does-not-exist.json"]))
    chain = explorer_module.build_chain(missing, ROOT)
    assert "missing" in chain["trail_end"]
    assert chain["findings"]
    interp = validate_claim(_claim(
        id="i", type="subjective-interpretation"))
    chain = explorer_module.build_chain(interp, ROOT)
    assert chain["trail_end"] == \
        "ends at human judgment (interpretation)"


# -- HTTP --------------------------------------------------------------


def test_lab_claims_list_show_register(server):
    call, _ = server
    status, body = call("GET", "/api/workbench/lab/claims")
    assert status == 200
    assert len(body["claims"]) == 11
    status, body = call(
        "GET", "/api/workbench/lab/claims?status=SUPPORTED")
    assert status == 200
    assert len(body["claims"]) == 6
    assert all(c["status"] == "SUPPORTED"
               for c in body["claims"])
    status, body = call(
        "GET", "/api/workbench/lab/claims/arena-h1-precision")
    assert status == 200
    assert body["trail_end"] == "complete"
    assert body["findings"] == []
    status, _ = call("GET", "/api/workbench/lab/claims/missing")
    assert status == 404
    new = _claim(id="http-1", text="Registered over HTTP.")
    status, body = call("POST", "/api/workbench/lab/claims", new)
    assert status == 201
    assert body["claim"]["status"] == "UNVERIFIED"
    status, _ = call("POST", "/api/workbench/lab/claims", new)
    assert status == 400
    bad = _claim(id="http-2", status="SUPPORTED")
    status, _ = call("POST", "/api/workbench/lab/claims", bad)
    assert status == 400


def test_lab_verify_demotes_bad_claim(server):
    call, _ = server
    bad = _claim(id="http-bad",
                 text="All 99/99 episodes passed.",
                 artifacts=["lab/fixtures/failing.log"])
    status, _ = call("POST", "/api/workbench/lab/claims", bad)
    assert status == 201
    status, body = call(
        "POST", "/api/workbench/lab/claims/http-bad/verify")
    assert status == 200
    assert body["demoted_to"] == "CONTRADICTED"
    assert body["claim"]["status"] == "CONTRADICTED"
    assert body["findings"]
    # Clean claims keep their status: verification never promotes.
    status, body = call(
        "POST", "/api/workbench/lab/claims/arena-h1-precision/verify")
    assert status == 200
    assert body["demoted_to"] is None
    assert body["claim"]["status"] == "SUPPORTED"
    status, _ = call(
        "POST", "/api/workbench/lab/claims/missing/verify")
    assert status == 404


def test_lab_cli_lists_shows_verifies(server):
    call, _ = server
    root = Path(__file__).resolve().parent.parent

    def run_cli(*argv):
        return subprocess.run(
            [sys.executable, "-m", "chimera", *argv],
            capture_output=True, text=True, timeout=180,
            cwd=str(root))

    done = run_cli("lab", "claims", "--server", call.base)
    assert done.returncode == 0, done.stderr
    assert len(json.loads(done.stdout)["claims"]) == 11
    done = run_cli("lab", "show", "--id", "va-precision-rerun",
                   "--server", call.base)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["trail_end"] == "complete"
    done = run_cli("lab", "verify", "--id", "repro-pilot-match",
                   "--server", call.base)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["demoted_to"] is None
