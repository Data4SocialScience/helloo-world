"""IR-12: run records are written only for a complete, unfiltered run.

Independent review of T1, finding F1. Each case runs pytest in a subprocess
on a small synthetic suite that uses this repository's run-record hooks
(tests/conftest.py), and checks whether records were written. A record is
evidence that every test of its scenario ran, so any run that filtered,
stopped early or was interrupted must write none and say why.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.support import BACKEND

INI = """\
[pytest]
testpaths = .
markers =
    scenario(id, partial=False): synthetic scenario
"""

# The synthetic suite loads the real hooks by importing them.
CONFTEST = "from tests.conftest import *  # noqa: F403\n"

SUITE = """\
import os
import pytest

pytestmark = pytest.mark.scenario("TS-98")


def test_a():
    assert os.environ.get("SYNTH_FAIL_A") != "1"


def test_b():
    if os.environ.get("SYNTH_INTERRUPT") == "1":
        raise KeyboardInterrupt


def test_c():
    pass
"""

OTHER = """\
import pytest


@pytest.mark.scenario("TS-99")
def test_d():
    pass
"""


def _suite(tmp_path: Path) -> Path:
    root = tmp_path / "suite"
    root.mkdir()
    (root / "pytest.ini").write_text(INI, encoding="utf-8")
    (root / "conftest.py").write_text(CONFTEST, encoding="utf-8")
    (root / "test_synthetic.py").write_text(SUITE, encoding="utf-8")
    (root / "test_other.py").write_text(OTHER, encoding="utf-8")
    return root


def _run(
    root: Path, *args: str, env: dict[str, str] | None = None
) -> tuple[subprocess.CompletedProcess[str], list[Path]]:
    out = root.parent / "records"
    full_env = {k: v for k, v in os.environ.items() if k not in ("PYTEST_ADDOPTS", "SYNTH_FAIL_A")}
    full_env.update(
        {
            "RUN_RECORDS_DIR": str(out),
            "PYTHONPATH": str(BACKEND),
            "BUILD_ID": "synthetic",
            "RUN_OPERATOR": "test",
        }
    )
    full_env.update(env or {})
    result = subprocess.run(
        [sys.executable, "-m", "pytest", *args],
        cwd=root,
        env=full_env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    return result, sorted(out.glob("TS-*.json")) if out.exists() else []


def test_IR12_full_run_writes_records(tmp_path: Path) -> None:
    result, records = _run(_suite(tmp_path))
    assert result.returncode == 0, result.stdout
    assert [p.name.split("_")[0] for p in records] == ["TS-98", "TS-99"]


def test_IR12_full_run_with_a_failure_writes_records(tmp_path: Path) -> None:
    result, records = _run(_suite(tmp_path), env={"SYNTH_FAIL_A": "1"})
    assert result.returncode == 1, result.stdout
    assert len(records) == 2


@pytest.mark.parametrize(
    ("args", "env"),
    [
        (["--deselect", "test_synthetic.py::test_b"], {}),
        (["--ignore", "test_other.py"], {}),
        (["--ignore-glob", "*other*"], {}),
        (["-k", "test_a"], {}),
        (["-m", "scenario"], {}),
        (["test_synthetic.py"], {}),
        ([], {"PYTEST_ADDOPTS": "--deselect test_synthetic.py::test_c"}),
        ([], {"PYTEST_ADDOPTS": "-k test_a"}),
        ([], {"PYTEST_ADDOPTS": "-p no:cacheprovider"}),
        (["--collect-only"], {}),
    ],
    ids=[
        "deselect",
        "ignore",
        "ignore-glob",
        "keyword",
        "markexpr",
        "node-ids",
        "addopts-deselect",
        "addopts-keyword",
        "addopts-any",
        "collect-only",
    ],
)
def test_IR12_filtered_run_writes_no_records(
    tmp_path: Path, args: list[str], env: dict[str, str]
) -> None:
    result, records = _run(_suite(tmp_path), *args, env=env)
    assert records == [], result.stdout
    assert "run records: not written" in result.stdout


@pytest.mark.parametrize("stop", [["-x"], ["--maxfail", "1"], ["--maxfail=1"]])
def test_IR12_run_stopped_early_writes_no_records(tmp_path: Path, stop: list[str]) -> None:
    result, records = _run(_suite(tmp_path), *stop, env={"SYNTH_FAIL_A": "1"})
    assert result.returncode == 1, result.stdout
    assert records == [], result.stdout
    assert "run records: not written" in result.stdout


def test_IR12_last_failed_run_writes_no_records(tmp_path: Path) -> None:
    root = _suite(tmp_path)
    _run(root, env={"SYNTH_FAIL_A": "1", "RUN_RECORDS_DIR": str(tmp_path / "first")})
    result, records = _run(root, "--lf", env={"SYNTH_FAIL_A": "1"})
    assert records == [], result.stdout
    assert "run records: not written" in result.stdout


def test_IR12_interrupted_run_writes_no_records(tmp_path: Path) -> None:
    result, records = _run(_suite(tmp_path), env={"SYNTH_INTERRUPT": "1"})
    assert result.returncode == 2, result.stdout
    assert records == [], result.stdout
    assert "run records: not written" in result.stdout
