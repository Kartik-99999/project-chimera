"""Run contracts-accuracy-v2 via the v1 runner (same code path)."""

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "contracts-accuracy-v1"))

import run_experiment as v1_runner  # noqa: E402


if __name__ == "__main__":
    v1_runner.main(HERE)
