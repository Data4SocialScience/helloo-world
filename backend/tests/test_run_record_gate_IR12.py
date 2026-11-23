"""IR-12: run records are written only for a complete, unfiltered run.

Independent review of T1, finding F1, and of PR #4, findings M1 to M3. Each
case builds a small synthetic suite laid out like backend/ (a pyproject.toml
beside a tests/ package), copies the real run-record hooks into it
(tests/conftest.py, tests/run_records.py, tests/support.py), runs pytest in a
subprocess and checks whether records were written. A record is evidence that
every test of its scenario ran, so any run that filtered, stopped early, lost
tests during collection or was interrupted must write none and say why.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from tests.support import BACKEND

HOOK_FILES = ["__init__.py", "conftest.py", "run_records.py", "support.py"]

PYPROJECT = """\
[tool.pytest.ini_options]
testpaths = ["tests"]
addopts = "{addopts}"
markers = [
    "scenario(id, partial=False): synthetic scenario",
]
"""

OTHER_INI = """\
[pytest]
testpaths = tests
markers =
    scenario(id, partial=False): synthetic scenario
"""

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

BROKEN_IMPORT = """\
import pytest

raise ImportError("synthetic collection failure")


@pytest.mark.scenario("TS-98")
def test_lost():
    pass
"""

MODULE_SKIP = """\
import pytest

pytest.skip("synthetic module-level skip", allow_module_level=True)


@pytest.mark.scenario("TS-98")
def test_lost():
    pass
"""

TEARDOWN_FAILS = """\
import pytest


@pytest.fixture
def resource():
    yield "synthetic"
    raise RuntimeError("synthetic cleanup failure")


@pytest.mark.scenario("TS-97")
def test_uses_resource(resource):
    assert resource == "synthetic"
"""


def _suite(
    tmp_path: Path, addopts: str = "-ra --strict-markers", extra: dict[str, str] | None = None
) -> Path:
    root = tmp_path / "suite"
    tests = root / "tests"
    (tests / "config").mkdir(parents=True)
    for name in HOOK_FILES:
        shutil.copy(BACKEND / "tests" / name, tests / name)
    shutil.copy(BACKEND / "tests" / "config" / "test.env", tests / "config" / "test.env")
    (root / "pyproject.toml").write_text(PYPROJECT.format(addopts=addopts), encoding="utf-8")
    (root / "other.ini").write_text(OTHER_INI, encoding="utf-8")
    (tests / "test_synthetic.py").write_text(SUITE, encoding="utf-8")
    (tests / "test_other.py").write_text(OTHER, encoding="utf-8")
    for name, text in (extra or {}).items():
        (tests / name).write_text(text, encoding="utf-8")
    return root


def _run(
    root: Path, *args: str, env: dict[str, str] | None = None, cwd: Path | None = None
) -> tuple[subprocess.CompletedProcess[str], dict[str, dict[str, Any]]]:
    out = root.parent / "records"
    full_env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("PYTEST_ADDOPTS", "SYNTH_FAIL_A", "SYNTH_INTERRUPT")
    }
    full_env.update(
        {
            "RUN_RECORDS_DIR": str(out),
            # The suite's own tests package comes first; testhooks from backend/.
            "PYTHONPATH": os.pathsep.join([str(root), str(BACKEND)]),
            "BUILD_ID": "synthetic",
            "RUN_OPERATOR": "test",
        }
    )
    full_env.update(env or {})
    result = subprocess.run(
        [sys.executable, "-m", "pytest", *args],
        cwd=cwd or root,
        env=full_env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    records = {
        p.name.split("_")[0]: json.loads(p.read_text(encoding="utf-8"))
        for p in (sorted(out.glob("TS-*.json")) if out.exists() else [])
    }
    return result, records


def _refused(result: subprocess.CompletedProcess[str], records: dict[str, Any]) -> None:
    assert records == {}, result.stdout
    assert "run records: not written" in result.stdout, result.stdout


def test_IR12_full_run_writes_records(tmp_path: Path) -> None:
    result, records = _run(_suite(tmp_path))
    assert result.returncode == 0, result.stdout
    assert sorted(records) == ["TS-98", "TS-99"]
    assert records["TS-98"]["result"] == "pass"


def test_IR12_full_run_with_a_failure_writes_records(tmp_path: Path) -> None:
    result, records = _run(_suite(tmp_path), env={"SYNTH_FAIL_A": "1"})
    assert result.returncode == 1, result.stdout
    assert sorted(records) == ["TS-98", "TS-99"]
    assert records["TS-98"]["result"] == "fail"


@pytest.mark.parametrize(
    ("args", "env"),
    [
        (["--deselect", "tests/test_synthetic.py::test_b"], {}),
        (["--ignore", "tests/test_other.py"], {}),
        (["--ignore-glob", "*other*"], {}),
        (["-k", "test_a"], {}),
        (["-m", "scenario"], {}),
        (["tests/test_synthetic.py"], {}),
        ([], {"PYTEST_ADDOPTS": "--deselect tests/test_synthetic.py::test_c"}),
        ([], {"PYTEST_ADDOPTS": "-k test_a"}),
        ([], {"PYTEST_ADDOPTS": "-p no:cacheprovider"}),
        (["--collect-only"], {}),
        # M1: options that select fewer tests without deselecting any
        (["-o", "python_functions=test_a"], {}),
        (["-o", "python_files=test_other.py"], {}),
        (["-o", "testpaths=tests/test_other.py"], {}),
        (["-c", "other.ini"], {}),
        # M2: a module lost during collection, with the run carrying on
        (["--continue-on-collection-errors"], {}),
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
        "override-python-functions",
        "override-python-files",
        "override-testpaths",
        "other-ini",
        "continue-on-collection-errors",
    ],
)
def test_IR12_filtered_run_writes_no_records(
    tmp_path: Path, args: list[str], env: dict[str, str]
) -> None:
    root = _suite(tmp_path, extra={"test_broken.py": BROKEN_IMPORT})
    if "--continue-on-collection-errors" not in args:
        (root / "tests" / "test_broken.py").unlink()
    result, records = _run(root, *args, env=env)
    _refused(result, records)


def test_IR12_run_from_a_subfolder_writes_no_records(tmp_path: Path) -> None:
    """M1: run from tests/, pytest finds the same rootdir but collects from
    the invocation folder."""
    root = _suite(tmp_path)
    result, records = _run(root, cwd=root / "tests")
    _refused(result, records)


def test_IR12_ini_addopts_outside_the_allowlist_write_no_records(tmp_path: Path) -> None:
    root = _suite(tmp_path, addopts="-ra --strict-markers --ignore=tests/test_other.py")
    result, records = _run(root)
    _refused(result, records)


def test_IR12_module_level_skip_writes_no_records(tmp_path: Path) -> None:
    """M2: a module skipped during collection loses its tests without a trace."""
    result, records = _run(_suite(tmp_path, extra={"test_skipped.py": MODULE_SKIP}))
    assert result.returncode == 0, result.stdout
    _refused(result, records)


def test_IR12_teardown_failure_is_recorded_as_not_passed(tmp_path: Path) -> None:
    """M3: a fixture whose cleanup step fails makes its test not passed."""
    result, records = _run(_suite(tmp_path, extra={"test_teardown.py": TEARDOWN_FAILS}))
    assert result.returncode == 1, result.stdout
    record = records["TS-97"]
    assert record["result"] == "fail", record
    assert record["observed_result"]["summary"] == "0 passed, 1 not passed"
    assert records["TS-98"]["result"] == "pass"


@pytest.mark.parametrize("stop", [["-x"], ["--maxfail", "1"], ["--maxfail=1"]])
def test_IR12_run_stopped_early_writes_no_records(tmp_path: Path, stop: list[str]) -> None:
    result, records = _run(_suite(tmp_path), *stop, env={"SYNTH_FAIL_A": "1"})
    assert result.returncode == 1, result.stdout
    _refused(result, records)


def test_IR12_last_failed_run_writes_no_records(tmp_path: Path) -> None:
    root = _suite(tmp_path)
    _run(root, env={"SYNTH_FAIL_A": "1", "RUN_RECORDS_DIR": str(tmp_path / "first")})
    result, records = _run(root, "--lf", env={"SYNTH_FAIL_A": "1"})
    _refused(result, records)


def test_IR12_interrupted_run_writes_no_records(tmp_path: Path) -> None:
    result, records = _run(_suite(tmp_path), env={"SYNTH_INTERRUPT": "1"})
    assert result.returncode == 2, result.stdout
    _refused(result, records)
