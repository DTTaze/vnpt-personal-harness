"""Run the harness and local-evaluation unit tests from one command."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory

REPOSITORY = Path(__file__).resolve().parents[1]
TEST_SUITES = ("tests", "local_eval")


def run_suites(launcher: list[str], environment: dict[str, str]) -> int:
    results = []
    for suite in TEST_SUITES:
        command = [*launcher, "-m", "unittest", "discover", "-s", suite]
        results.append(subprocess.run(command, cwd=REPOSITORY, env=environment, check=False).returncode)
    return int(any(results))


def run_coverage(environment: dict[str, str]) -> int:
    with TemporaryDirectory(prefix="personal-harness-coverage-") as directory:
        coverage_environment = {**environment, "COVERAGE_FILE": str(Path(directory) / ".coverage")}
        launcher = [
            sys.executable,
            "-m",
            "coverage",
            "run",
            "--branch",
            "--parallel-mode",
            "--source=src/personal_harness,local_eval",
            "--omit=*/local_eval/test_*.py",
        ]
        if run_suites(launcher, coverage_environment):
            return 1
        coverage = [sys.executable, "-m", "coverage"]
        merge = subprocess.run([*coverage, "combine"], cwd=REPOSITORY, env=coverage_environment, check=False)
        if merge.returncode:
            return merge.returncode
        return subprocess.run(
            [*coverage, "report", "--show-missing"], cwd=REPOSITORY, env=coverage_environment, check=False
        ).returncode


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--coverage", action="store_true", help="Measure branch coverage with coverage.py.")
    options = parser.parse_args()
    environment = dict(os.environ)
    source = str(REPOSITORY / "src")
    if previous_path := environment.get("PYTHONPATH"):
        source += os.pathsep + previous_path
    environment["PYTHONPATH"] = source
    if options.coverage:
        if find_spec("coverage") is None:
            parser.error("--coverage requires coverage.py in the active Python environment")
        return run_coverage(environment)
    return run_suites([sys.executable], environment)


if __name__ == "__main__":
    raise SystemExit(main())
