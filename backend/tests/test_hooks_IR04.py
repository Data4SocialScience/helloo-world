"""IR-04: named test hooks, present in test builds only."""

from __future__ import annotations

import re
import zipfile
from pathlib import Path

import pytest

# docs/spec/verification.md IR-04, listed here rather than imported.
SPEC_HOOKS = {
    "after_epoch_raise",
    "after_response_written",
    "before_intent_flush",
    "after_intent_flush",
    "before_persist_commit",
    "plan_after_confirmation_point",
    "plan_before_commit",
    "plan_after_commit",
    "plan_hold_txn_fail",
    "cut_singleton_connection",
    "queue_write_fail",
}


def test_IR04_hook_names_match_the_specification() -> None:
    from app.hooks import HOOK_NAMES

    assert set(HOOK_NAMES) == SPEC_HOOKS


def test_IR04_unknown_hook_name_is_rejected() -> None:
    from app.hooks import checkpoint

    with pytest.raises(ValueError, match="unknown test hook"):
        checkpoint("not_a_hook")


def test_IR04_checkpoint_does_nothing_without_the_test_registry() -> None:
    from app.hooks import checkpoint

    checkpoint("after_epoch_raise")  # no registry installed: a no-op


def test_IR04_test_registry_records_hits_and_runs_handlers() -> None:
    import testhooks
    from app.hooks import checkpoint

    seen: list[str] = []
    with testhooks.installed() as registry:
        registry.on("queue_write_fail", lambda: seen.append("handled"))
        checkpoint("queue_write_fail")
        checkpoint("after_epoch_raise")
    assert registry.hits == ["queue_write_fail", "after_epoch_raise"]
    assert seen == ["handled"]
    checkpoint("queue_write_fail")  # uninstalled again: no-op
    assert registry.hits == ["queue_write_fail", "after_epoch_raise"]


def _wheel(path: Path, members: dict[str, str]) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        for name, text in members.items():
            zf.writestr(name, text)
    return path


def test_IR04_build_check_rejects_a_wheel_with_test_hooks(tmp_path: Path) -> None:
    from scripts.check_prod_build import check_wheel

    bad = _wheel(
        tmp_path / "bad.whl",
        {
            "app/__init__.py": "",
            "testhooks/__init__.py": "",
            "parvarish_backend-0.1.0.dist-info/METADATA": "Requires-Dist: fastapi\n",
        },
    )
    assert any("testhooks" in p for p in check_wheel(bad))


def test_IR04_build_check_rejects_app_code_importing_test_hooks(tmp_path: Path) -> None:
    from scripts.check_prod_build import check_wheel

    bad = _wheel(
        tmp_path / "bad.whl",
        {
            "app/x.py": "import testhooks\n",
            "parvarish_backend-0.1.0.dist-info/METADATA": "Requires-Dist: fastapi\n",
        },
    )
    assert any("imports the test-hook package" in p for p in check_wheel(bad))


def test_IR04_build_check_rejects_dev_dependencies(tmp_path: Path) -> None:
    from scripts.check_prod_build import check_wheel

    bad = _wheel(
        tmp_path / "bad.whl",
        {
            "app/__init__.py": "",
            "parvarish_backend-0.1.0.dist-info/METADATA": "Requires-Dist: pytest>=8\n",
        },
    )
    assert any("pytest" in p for p in check_wheel(bad))


@pytest.mark.parametrize(
    "source",
    [
        "from app.hooks import install\ninstall(object())\n",
        "from app import hooks\nhooks.install(object())\n",
        "import app.hooks\napp.hooks.install(registry=None)\n",
        # Indirect installs (re-review of 9bda1a2, Minor 2)
        "from app.hooks import install as i\ni(object())\n",
        "from app.hooks import install\n",
        "from ..hooks import install\n",
        "from app.hooks import *\n",
        "from app import hooks\nhooks._registry = object()\n",
        "from app import hooks\nsetattr(hooks, '_registry', object())\n",
        "from app import hooks\ngetattr(hooks, 'install')(object())\n",
        "from app import hooks\nvars(hooks)['install'](object())\n",
        "from app import hooks\nadd = hooks.install\nadd(object())\n",
    ],
    ids=[
        "name_call",
        "attribute_call",
        "dotted_attribute_call",
        "aliased_import",
        "plain_import",
        "relative_import",
        "star_import",
        "registry_assignment",
        "registry_setattr",
        "getattr_install",
        "vars_subscript",
        "attribute_reference",
    ],
)
def test_IR04_build_check_rejects_production_code_installing_a_registry(
    tmp_path: Path, source: str
) -> None:
    """Only the test-only package may install a hook registry."""
    from scripts.check_prod_build import check_wheel

    bad = _wheel(
        tmp_path / "bad.whl",
        {
            "app/__init__.py": "",
            "app/hooks.py": "def install(registry):\n    pass\n",
            "app/core/startup.py": source,
            "parvarish_backend-0.1.0.dist-info/METADATA": "Requires-Dist: fastapi\n",
        },
    )
    problems = check_wheel(bad)
    assert any("app/core/startup.py" in p and "install" in p for p in problems), problems


def test_IR04_build_check_allows_install_defined_in_hooks_module(tmp_path: Path) -> None:
    from scripts.check_prod_build import check_wheel

    good = _wheel(
        tmp_path / "good.whl",
        {
            "app/hooks.py": "def install(registry):\n    pass\n",
            "app/server.py": "# install( in a comment is not a call\nx = 'install('\n",
            "app/core/uses_hooks.py": (
                "from app import hooks\nfrom app.hooks import checkpoint\n"
                "hooks.checkpoint('after_epoch_raise')\ncheckpoint('queue_write_fail')\n"
            ),
            "parvarish_backend-0.1.0.dist-info/METADATA": "Requires-Dist: fastapi\n",
        },
    )
    assert check_wheel(good) == []


def test_IR04_build_check_allows_the_approved_runtime_packages(tmp_path: Path) -> None:
    """Decision F (25 Dec 2026): PyJWT with cryptography, and httpx, run in
    the production service to check Supabase's tokens and fetch its keys."""
    from scripts.check_prod_build import check_wheel

    good = _wheel(
        tmp_path / "good.whl",
        {
            "app/__init__.py": "",
            "parvarish_backend-0.1.0.dist-info/METADATA": (
                "Requires-Dist: fastapi>=0.115\n"
                "Requires-Dist: pyjwt[crypto]>=2.15.1\n"
                "Requires-Dist: httpx>=0.28.1\n"
            ),
        },
    )
    assert check_wheel(good) == []


def test_IR04_project_runtime_dependencies_are_the_approved_ones() -> None:
    import tomllib

    from scripts.check_prod_build import DEV_ONLY

    project = tomllib.loads((Path(__file__).resolve().parents[1] / "pyproject.toml").read_text())
    names = {
        re.split(r"[\s<>=!~;\[]", requirement)[0].lower()
        for requirement in project["project"]["dependencies"]
    }
    assert {"pyjwt", "httpx"} <= names
    assert any(r.startswith("pyjwt[crypto]") for r in project["project"]["dependencies"])
    assert not names & DEV_ONLY


@pytest.mark.parametrize(
    "source",
    [
        "KID = 'parvarish-test-signing-key-1'\n",
        "SEED = b'parvarish synthetic test signing key, never trusted outside test builds:'\n",
        "from testhooks.signin import key_set\n",
        "import testhooks.signin as s\n",
    ],
    ids=["key-id", "key-seed", "from-import", "module-import"],
)
def test_IR04_build_check_rejects_the_test_signing_key(tmp_path: Path, source: str) -> None:
    """The fake sign-in (testhooks/signin.py) never reaches production: not
    its module, not its key id, not the seed its key is derived from."""
    from scripts.check_prod_build import check_wheel

    bad = _wheel(
        tmp_path / "bad.whl",
        {
            "app/__init__.py": "",
            "app/auth/keys.py": source,
            "parvarish_backend-0.1.0.dist-info/METADATA": "Requires-Dist: fastapi\n",
        },
    )
    problems = check_wheel(bad)
    assert any("app/auth/keys.py" in p for p in problems), problems
    if "testhooks" not in source:
        assert any("test signing key" in p for p in problems), problems


def test_IR04_build_check_names_the_test_key_markers_from_testhooks() -> None:
    """The markers the check looks for are the fake sign-in's own."""
    from scripts.check_prod_build import TEST_KEY_MARKERS
    from testhooks import signin

    assert signin.TEST_KEY_ID in TEST_KEY_MARKERS
    assert signin.TEST_KEY_SEED.decode() in TEST_KEY_MARKERS


def test_IR04_build_check_accepts_a_clean_wheel(tmp_path: Path) -> None:
    from scripts.check_prod_build import check_wheel

    good = _wheel(
        tmp_path / "good.whl",
        {
            "app/__init__.py": "",
            "app/hooks.py": "HOOK_NAMES = frozenset()\n",
            "parvarish_backend-0.1.0.dist-info/METADATA": "Requires-Dist: fastapi>=0.115\n",
        },
    )
    assert check_wheel(good) == []
