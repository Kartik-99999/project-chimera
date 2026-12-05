"""Veritas CLI: verify contracts offline.

Stable exit codes (part of the interface):

- 0  verified-success
- 1  verified-failure
- 2  unavailable (insufficient evidence — inspect the checks)
- 3  error (bad CLI usage, unreadable files, malformed contract,
   malformed input, plugin trust refusal)

Usage:

    python -m veritas verify --contract C.json --observations O.json \\
        --input I.json --run RUN --task TASK [--now ISO]
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import List, Optional

EXIT_CODES = {"verified-success": 0, "verified-failure": 1,
              "unavailable": 2}


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:  # noqa: D102
        self.print_usage(sys.stderr)
        self.exit(3, f"{self.prog}: error: {message}\n")


def _load_json(path: str) -> object:
    try:
        with open(path, "rb") as fh:
            data = fh.read(8 * 1024 * 1024 + 1)
    except OSError as exc:
        raise _CliError(f"cannot read {path}: {exc}") from exc
    if len(data) > 8 * 1024 * 1024:
        raise _CliError(f"{path} exceeds size cap")
    try:
        return json.loads(data.decode("utf-8"))
    except ValueError as exc:
        raise _CliError(f"{path} is not JSON: {exc}") from exc


class _CliError(Exception):
    pass


def main(argv: Optional[List[str]] = None) -> int:
    from veritas import contracts as contracts_module

    parser = _Parser(
        prog="veritas",
        description="Verify a Veritas contract offline "
                    "(no model, browser, or key).",
        epilog="Exit codes: 0 verified-success, 1 verified-failure, "
               "2 unavailable, 3 error.")
    parser.add_argument("command", choices=["verify", "version"])
    parser.add_argument("--contract", default=None)
    parser.add_argument("--observations", default=None)
    parser.add_argument("--input", dest="input_path", default=None)
    parser.add_argument("--run", default=None)
    parser.add_argument("--task", default=None)
    parser.add_argument("--now", default=None,
                        help="ISO now for max-age checks "
                             "(default: wall clock)")
    args = parser.parse_args(argv)
    if args.command == "version":
        from veritas import VERITAS_VERSION

        print(json.dumps({"veritas": VERITAS_VERSION}))
        return 0
    for flag in ("contract", "observations", "run", "task"):
        if not getattr(args, flag):
            parser.error(f"verify needs --{flag}")
    try:
        spec = _load_json(args.contract)
        observations = _load_json(args.observations)
        task_input = _load_json(args.input_path) \
            if args.input_path else {}
        now = None
        if args.now:
            from veritas import observations as obs_module

            now = obs_module.parse_ts(args.now)
            if now is None:
                raise _CliError("--now is not an ISO timestamp")
        verdict = contracts_module.judge(
            spec, observations, task_input, run_id=args.run,
            task=args.task, now=now)
    except _CliError as exc:
        print(f"veritas: error: {exc}", file=sys.stderr)
        return 3
    except Exception as exc:  # noqa: BLE001 — errors exit 3
        print(f"veritas: error: {type(exc).__name__}: {exc}",
              file=sys.stderr)
        return 3
    print(json.dumps(verdict.to_dict(), indent=2, sort_keys=True))
    return EXIT_CODES[verdict.status]


if __name__ == "__main__":
    raise SystemExit(main())
