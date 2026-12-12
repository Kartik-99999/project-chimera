"""The ``chimera`` command: one CLI over the shipped modules.

Subcommands delegate to the existing module entry points (veritas,
bundles, receipts, workbench server) or to the public SDK — no new
logic, just stable documented plumbing.

Exit codes (stable): 0 ok / verified-success, 1 domain-false
(verify-failure, deny, non-success terminal), 2 usage, 3 error.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any, List, Optional

EXIT_OK = 0
EXIT_FALSE = 1
EXIT_USAGE = 2
EXIT_ERROR = 3


def _json(data: Any) -> str:
    return json.dumps(data, indent=2, sort_keys=True)


def _read_json_arg(text: str, what: str) -> Any:
    try:
        return json.loads(text)
    except ValueError as exc:
        print(f"chimera: error: {what} is not JSON: {exc}",
              file=sys.stderr)
        raise SystemExit(EXIT_ERROR) from exc


def cmd_doctor(_args: Any) -> int:
    """Environment report: interpreter, packages, browser."""
    import platform

    report: dict = {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "packages": {},
        "browser": {"chromium": "unknown"},
    }
    import importlib

    for name in ("chimera", "adapters", "benchmarks", "workbench",
                 "veritas", "guard", "nexus", "tools", "mcp",
                 "sandbox"):
        try:
            module = importlib.import_module(name)
            report["packages"][name] = getattr(
                module, "__file__", "ok") is not None
        except Exception as exc:  # noqa: BLE001 — reported, not fatal
            report["packages"][name] = f"missing: {exc}"
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            exe = pw.chromium.executable_path
        import os

        report["browser"] = {
            "chromium": "ready" if os.path.exists(exe)
            else f"missing executable: {exe}",
        }
    except ImportError:
        report["browser"] = {
            "chromium": "playwright not installed "
                        "(pip install 'chimera[browser]' or playwright)"}
    except Exception as exc:  # noqa: BLE001 — reported, not fatal
        report["browser"] = {"chromium": f"unavailable: {exc}"}
    try:
        from tools import sandbox as sandbox_module

        _prefix, label = sandbox_module.sandbox_prefix()
        report["sandbox"] = {
            "label": label,
            "untrusted_codecheck": "refused" if not _prefix
            else "sandboxed",
        }
    except Exception as exc:  # noqa: BLE001 — reported, not fatal
        report["sandbox"] = {"label": f"unavailable: {exc}"}
    print(_json(report))
    broken = [k for k, v in report["packages"].items() if v is not True]
    return EXIT_ERROR if broken else EXIT_OK


def cmd_serve(args: Any) -> int:
    from workbench.server import main as serve_main

    argv: List[str] = []
    if args.port is not None:
        argv += ["--port", str(args.port)]
    if args.root is not None:
        argv += ["--root", args.root]
    if args.no_import:
        argv.append("--no-import")
    return int(serve_main(argv))


def cmd_run(args: Any) -> int:
    from chimera.sdk import ChimeraError, Client, SubmitRequest

    params: Any = {}
    for item in args.param or []:
        if "=" not in item:
            print(f"chimera: error: --param needs k=v, got {item!r}",
                  file=sys.stderr)
            return EXIT_USAGE
        key, value = item.split("=", 1)
        params[key] = value
    if args.params_json:
        file_params = _read_json_arg(args.params_json, "--params-json")
        if not isinstance(file_params, dict):
            print("chimera: error: --params-json must be an object",
                  file=sys.stderr)
            return EXIT_USAGE
        params.update(file_params)
    try:
        client = Client(args.server, timeout=args.timeout)
        exec_id = client.submit(SubmitRequest(
            workflow_id=args.workflow, driver=args.driver,
            params=params, profile=args.profile,
            confirm_profile=args.confirm_profile,
            approval=args.approval))
        record = client.wait(exec_id, timeout=args.timeout)
    except ChimeraError as exc:
        print(f"chimera: error: {exc.message}", file=sys.stderr)
        return EXIT_ERROR
    print(_json({
        "id": record.id, "workflow_id": record.workflow_id,
        "driver": record.driver, "status": record.status,
        "verdict": record.verdict,
        "checks": [{"check_id": c.check_id, "satisfied": c.satisfied,
                    "detail": c.detail} for c in record.checks],
        "failure": None if record.failure is None else {
            "stage": record.failure.stage,
            "reason": record.failure.reason,
            "check_id": record.failure.check_id,
            "action_seq": record.failure.action_seq,
            "error_type": record.failure.error_type,
            "undecided": record.failure.undecided},
        "error_type": record.error_type, "error": record.error}))
    return EXIT_OK if record.verdict == "verified-success" else EXIT_FALSE


def cmd_verify(args: Any, rest: List[str]) -> int:
    from veritas.__main__ import main as veritas_main

    argv = [args.veritas_command] + rest
    for flag in ("contract", "observations", "input", "run", "task",
                 "now"):
        value = getattr(args, flag, None)
        if value is not None:
            argv += [f"--{flag}", value]
    return int(veritas_main(argv))


def cmd_replay(args: Any) -> int:
    from benchmarks.bundles import main as bundles_main

    argv = ["verify", args.bundle]
    if args.run_id is not None:
        argv += ["--run-id", args.run_id]
    if args.run_started is not None:
        argv += ["--run-started", args.run_started]
    return int(bundles_main(argv))


def cmd_receipt(_args: Any, rest: List[str]) -> int:
    from benchmarks.receipts import main as receipts_main

    return int(receipts_main(rest))


def cmd_codecheck(rest: List[str]) -> int:
    from veritas.codecheck import main as codecheck_main

    return int(codecheck_main(rest))


def cmd_policy(args: Any) -> int:
    from guard import authz as authz_module

    scope = _read_json_arg(args.scope_json, "--scope-json")
    if not isinstance(scope, dict):
        print("chimera: error: --scope-json must be an object",
              file=sys.stderr)
        return EXIT_USAGE
    gateway = authz_module.AuthorizationGateway()
    decision = gateway.decide(args.action, scope)
    print(_json({"action": args.action, "scope": scope,
                 "effect": decision.effect,
                 "reason": decision.reason}))
    return EXIT_OK if decision.effect == "allow" else EXIT_FALSE


def cmd_inspect(args: Any) -> int:
    from chimera.sdk import ChimeraError, Client

    try:
        client = Client(args.server, timeout=args.timeout)
        record = client.get(args.execution)
        events = client.events(args.execution)
        graph = client.graph(args.execution)
    except ChimeraError as exc:
        print(f"chimera: error: {exc.message}", file=sys.stderr)
        return EXIT_ERROR
    if args.format == "text":
        lines = [
            f"run      {record.id}",
            f"workflow {record.workflow_id} ({record.driver})",
            f"status   {record.status} / {record.verdict}",
            "checks   " + (", ".join(
                f"{c.check_id}="
                f"{'pass' if c.satisfied is True else 'fail' if c.satisfied is False else '?'}"
                for c in record.checks) or "(none)"),
            f"events   {len(events)} recorded",
        ]
        if record.failure is not None:
            lines.append(f"failure  {record.failure.stage}: "
                         f"{record.failure.reason}")
        print("\n".join(lines))
        return EXIT_OK
    print(_json({
        "execution": {
            "id": record.id, "workflow_id": record.workflow_id,
            "driver": record.driver, "status": record.status,
            "verdict": record.verdict,
            "checks": [{"check_id": c.check_id,
                        "satisfied": c.satisfied, "detail": c.detail}
                       for c in record.checks]},
        "failure": None if record.failure is None else {
            "stage": record.failure.stage,
            "reason": record.failure.reason},
        "events": [{"seq": e.seq, "kind": e.kind, "source": e.source,
                    "summary": e.summary, "redacted": e.redacted}
                   for e in events],
        "graph": {"nodes": len(graph.get("nodes", [])),
                  "edges": len(graph.get("edges", [])),
                  "replay": graph.get("replay")}}))
    return EXIT_OK


def cmd_recover(args: Any) -> int:
    import json as json_module

    from chimera.sdk import ChimeraError, Client

    try:
        approvals = json_module.loads(args.approvals_json)
    except ValueError:
        print("chimera: error: --approvals-json is not valid JSON",
              file=sys.stderr)
        return EXIT_USAGE
    if not isinstance(approvals, dict):
        print("chimera: error: --approvals-json must be an object",
              file=sys.stderr)
        return EXIT_USAGE
    try:
        client = Client(args.server, timeout=args.timeout)
        result = client.recover(
            args.execution, args.strategy, args.reason,
            approvals=approvals, approval=args.approval)
    except ChimeraError as exc:
        print(f"chimera: error: {exc.message}", file=sys.stderr)
        return EXIT_ERROR
    print(_json(result))
    return EXIT_OK if result.get("status") in ("done",) \
        or result.get("duplicate") else EXIT_FALSE


def cmd_benchmark(args: Any) -> int:
    from benchmarks import contracts as contracts_module

    names = contracts_module.default_registry()
    if args.list:
        print(_json({"contracts": list(names)}))
        return EXIT_OK
    from pathlib import Path

    from benchmarks import manifest as manifest_module
    from benchmarks.runner import check_policy_alignment

    target = args.validate
    if target in ("dev", "eval"):
        target = str(Path(manifest_module.__file__).resolve().parent
                     / "manifests" / f"{target}-v1.json")
    try:
        manifest = manifest_module.load_manifest(Path(target))
        check_policy_alignment(manifest)
    except ValueError as exc:
        print(f"chimera: error: invalid manifest: {exc}",
              file=sys.stderr)
        return EXIT_FALSE
    print(_json({
        "manifest": target, "valid": True,
        "manifest_id": manifest.manifest_id,
        "scenarios": [s.id for s in manifest.scenarios],
        "contracts": list(names)}))
    return EXIT_OK


def cmd_studio(args: Any) -> int:
    from chimera.sdk import ChimeraError, Client

    params = _read_json_arg(args.params_json, "--params-json")
    if not isinstance(params, dict):
        print("chimera: error: --params-json must be an object",
              file=sys.stderr)
        return EXIT_USAGE
    try:
        client = Client(args.server, timeout=args.timeout)
        action = args.action
        if action == "dryrun":
            if not args.id:
                print("chimera: error: dryrun needs --id",
                      file=sys.stderr)
                return EXIT_USAGE
            print(_json(client.studio_dryrun(
                args.id, params.get("variables"))))
        elif action == "export":
            if not args.id:
                print("chimera: error: export needs --id",
                      file=sys.stderr)
                return EXIT_USAGE
            print(_json(client.studio_export(args.id)))
        elif action == "import":
            if not args.file:
                print("chimera: error: import needs --file",
                      file=sys.stderr)
                return EXIT_USAGE
            with open(args.file, encoding="utf-8") as fh:
                payload = json.load(fh)
            print(_json({"id": client.studio_import(payload)}))
        elif action == "templates":
            print(_json({"templates": client.studio_templates()}))
        elif action == "template":
            if not args.id:
                print("chimera: error: template needs --id",
                      file=sys.stderr)
                return EXIT_USAGE
            print(_json(client.studio_template(args.id)))
        elif action == "schedules":
            print(_json({"schedules": client.studio_schedules()}))
        elif action == "schedule":
            if not args.id:
                print("chimera: error: schedule needs --id",
                      file=sys.stderr)
                return EXIT_USAGE
            print(_json(client.studio_schedule(args.id)))
        elif action == "stop-schedule":
            if not args.id:
                print("chimera: error: stop-schedule needs --id",
                      file=sys.stderr)
                return EXIT_USAGE
            print(_json(client.studio_schedule_stop(args.id)))
        return EXIT_OK
    except ChimeraError as exc:
        print(f"chimera: error: {exc.message}", file=sys.stderr)
        return EXIT_ERROR
    except (OSError, ValueError) as exc:
        print(f"chimera: error: {exc}", file=sys.stderr)
        return EXIT_ERROR


def cmd_lab(args: Any) -> int:
    from chimera.sdk import ChimeraError, Client

    try:
        client = Client(args.server, timeout=args.timeout)
        if args.action == "claims":
            print(_json(client.claims(
                status=args.status, claim_type=args.claim_type)))
        elif args.action in ("show", "verify"):
            if not args.id:
                print(f"chimera: error: {args.action} needs --id",
                      file=sys.stderr)
                return EXIT_USAGE
            if args.action == "show":
                print(_json(client.claim(args.id)))
            else:
                print(_json(client.verify_claim(args.id)))
        return EXIT_OK
    except ChimeraError as exc:
        print(f"chimera: error: {exc.message}", file=sys.stderr)
        return EXIT_ERROR


def cmd_openapi(args: Any) -> int:
    from workbench.openapi import spec as openapi_spec

    text = _json(openapi_spec())
    if args.write:
        with open(args.write, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
        print(f"wrote {args.write}")
        return EXIT_OK
    print(text)
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="chimera",
        description="Chimera: verify claims, run tasks, inspect "
                    "evidence. Exit codes: 0 ok/success, 1 "
                    "domain-false, 2 usage, 3 error.")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("doctor", help="report environment readiness")

    p = sub.add_parser("serve", help="start the local workbench API")
    p.add_argument("--port", type=int, default=None)
    p.add_argument("--root", default=None)
    p.add_argument("--no-import", action="store_true")

    p = sub.add_parser("run",
                       help="submit a task and wait for the verdict")
    p.add_argument("--server", default="http://127.0.0.1:8130")
    p.add_argument("--workflow", required=True)
    p.add_argument("--driver", required=True)
    p.add_argument("--param", action="append", default=[],
                   help="param k=v (repeatable; string values)")
    p.add_argument("--params-json", default=None)
    p.add_argument("--profile", default=None)
    p.add_argument("--confirm-profile", action="store_true")
    p.add_argument("--approval", default=None)
    p.add_argument("--timeout", type=float, default=300.0)

    p = sub.add_parser("verify", help="judge a Veritas contract")
    p.add_argument("veritas_command", nargs="?", default="verify",
                   choices=["verify", "version"],
                   help="veritas subcommand (default: verify)")
    p.add_argument("--contract", default=None)
    p.add_argument("--observations", default=None)
    p.add_argument("--input", dest="input", default=None)
    p.add_argument("--run", default=None)
    p.add_argument("--task", default=None)
    p.add_argument("--now", default=None)

    p = sub.add_parser("replay",
                       help="re-verify an evidence bundle offline")
    p.add_argument("bundle")
    p.add_argument("--run-id", default=None)
    p.add_argument("--run-started", default=None)

    sub.add_parser("receipt",
                   help="receipt show|sign|redact|verify "
                        "(see chimera receipt --help)")

    sub.add_parser("codecheck",
                   help="verify a coding-agent claim "
                        "(see chimera codecheck --help)")

    p = sub.add_parser("studio", help="studio workflows over HTTP")
    p.add_argument("action", choices=[
        "dryrun", "export", "import", "templates", "template",
        "schedules", "schedule", "stop-schedule"])
    p.add_argument("--server", default="http://127.0.0.1:8130")
    p.add_argument("--id", default=None)
    p.add_argument("--file", default=None,
                   help="import payload path (import only)")
    p.add_argument("--params-json", default="{}")
    p.add_argument("--timeout", type=float, default=30.0)

    p = sub.add_parser("policy", help="dry-run an authorization check")
    p.add_argument("policy_command", choices=["check"])
    p.add_argument("--action", required=True)
    p.add_argument("--scope-json", default="{}")

    p = sub.add_parser("inspect", help="inspect a finished run")
    p.add_argument("execution")
    p.add_argument("--server", default="http://127.0.0.1:8130")
    p.add_argument("--format", choices=["json", "text"],
                   default="text")
    p.add_argument("--timeout", type=float, default=30.0)

    p = sub.add_parser("benchmark",
                       help="list contracts / validate manifests")
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--list", action="store_true")
    group.add_argument("--validate", default=None,
                       help="dev, eval, or a manifest path")

    p = sub.add_parser("recover",
                       help="run one recovery plan on a finished run")
    p.add_argument("execution")
    p.add_argument("--strategy", required=True,
                   choices=["retry", "compensate", "rollback",
                            "manual"])
    p.add_argument("--reason", required=True)
    p.add_argument("--approvals-json", default="{}")
    p.add_argument("--approval", default=None)
    p.add_argument("--server", default="http://127.0.0.1:8130")
    p.add_argument("--timeout", type=float, default=300.0)

    p = sub.add_parser("lab", help="claim ledger over HTTP")
    p.add_argument("action", choices=["claims", "show", "verify"])
    p.add_argument("--server", default="http://127.0.0.1:8130")
    p.add_argument("--id", default=None)
    p.add_argument("--status", default=None)
    p.add_argument("--type", dest="claim_type", default=None)
    p.add_argument("--timeout", type=float, default=120.0)

    p = sub.add_parser("openapi", help="print the API specification")
    p.add_argument("--write", default=None,
                   help="write docs/openapi.json instead of printing")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    # `receipt`/`codecheck` own their own subcommand help: split early.
    raw = list(sys.argv[1:] if argv is None else argv)
    if raw[:1] == ["receipt"]:
        return cmd_receipt(None, raw[1:])
    if raw[:1] == ["codecheck"]:
        return cmd_codecheck(raw[1:])
    try:
        args = parser.parse_args(raw)
    except SystemExit as exc:
        return EXIT_USAGE if exc.code == 2 else int(exc.code or 0)
    try:
        if args.command == "doctor":
            return cmd_doctor(args)
        if args.command == "serve":
            return cmd_serve(args)
        if args.command == "run":
            return cmd_run(args)
        if args.command == "verify":
            return cmd_verify(args, [])
        if args.command == "replay":
            return cmd_replay(args)
        if args.command == "policy":
            return cmd_policy(args)
        if args.command == "inspect":
            return cmd_inspect(args)
        if args.command == "recover":
            return cmd_recover(args)
        if args.command == "benchmark":
            return cmd_benchmark(args)
        if args.command == "openapi":
            return cmd_openapi(args)
        if args.command == "studio":
            return cmd_studio(args)
        if args.command == "lab":
            return cmd_lab(args)
    except BrokenPipeError:
        return EXIT_ERROR
    except SystemExit as exc:
        code = exc.code
        return code if isinstance(code, int) else EXIT_ERROR
    except Exception as exc:  # noqa: BLE001 — errors exit 3
        print(f"chimera: error: {type(exc).__name__}: {exc}",
              file=sys.stderr)
        return EXIT_ERROR
    return EXIT_USAGE


if __name__ == "__main__":
    raise SystemExit(main())
