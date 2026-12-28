"""Production build check (IR-04): test hooks and test code are absent.

Builds the production wheel with uv and fails if it contains anything but the
`app` package and its metadata, if any module in it imports the test-hook
package, if any module other than `app/hooks.py` could install a hook
registry (only the test-only package may, so every checkpoint stays a no-op
in production; `registry_access` says what is and is not caught), or if it
depends on a development-only package or carries the test signing key's id
or seed. Also checks that the production
Dockerfile copies only the `app` package.

Run: `make check-prod-build`.
"""

from __future__ import annotations

import ast
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
DOCKERFILE = BACKEND / "Dockerfile"
DEV_ONLY = {"pytest", "ruff", "mypy", "openapi-spec-validator", "jsonschema", "referencing"}
# The fake sign-in's key id and seed (testhooks/signin.py; a test keeps them
# equal). Neither may appear in any file of the production package.
TEST_KEY_MARKERS = (
    "parvarish-test-signing-key-1",
    "parvarish synthetic test signing key, never trusted outside test builds:",
)
_IMPORTS_HOOKS = re.compile(r"^\s*(from|import)\s+testhooks\b", re.MULTILINE)
HOOKS_MODULE = "app/hooks.py"


_REGISTRY_NAMES = frozenset({"install", "_registry"})


def registry_access(source: str) -> list[str]:
    """Ways this module could install a hook registry; empty if none.

    Fails on any use of the name `install` (a call, a reference such as
    `x = hooks.install`, or an import of it under any alias), on any attribute
    named `install` or `_registry` (so `hooks._registry = x`), on a star
    import from a module named `hooks`, and on the string "install" or
    "_registry" anywhere (so `getattr(hooks, "install")`, `setattr(...)` and
    `vars(hooks)["install"]`). A module that cannot be parsed fails.

    It does not catch a name built at run time (for example by joining
    strings), access through `importlib`, `exec`, `eval` or the garbage
    collector, or code outside the wheel. It is a guard against mistakes,
    not against deliberate evasion; review covers the rest.
    """
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return ["cannot be parsed, so cannot be checked"]
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id == "install":
            found.append("uses the name install")
        elif isinstance(node, ast.Attribute) and node.attr in _REGISTRY_NAMES:
            found.append(f"uses the attribute {node.attr}")
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name in _REGISTRY_NAMES:
                    found.append(f"imports {alias.name}")
                elif alias.name == "*" and (node.module or "").split(".")[-1] == "hooks":
                    found.append("star-imports a hooks module")
        elif isinstance(node, ast.Constant) and node.value in _REGISTRY_NAMES:
            found.append(f"names {node.value!r} in a string")
    return found


def check_wheel(wheel: Path) -> list[str]:
    problems: list[str] = []
    with zipfile.ZipFile(wheel) as zf:
        for name in zf.namelist():
            top = name.split("/", 1)[0]
            if top != "app" and not top.endswith(".dist-info"):
                problems.append(f"wheel contains {name}, outside the app package")
            if "testhooks" in name:
                problems.append(f"wheel contains test-hook file {name}")
            if top == "app":
                content = zf.read(name)
                if any(marker.encode("utf-8") in content for marker in TEST_KEY_MARKERS):
                    problems.append(f"{name} holds the test signing key's id or seed")
            if name.endswith(".py") and top == "app":
                source = zf.read(name).decode("utf-8", errors="replace")
                if _IMPORTS_HOOKS.search(source):
                    problems.append(f"{name} imports the test-hook package")
                if name != HOOKS_MODULE:
                    for reason in registry_access(source):
                        problems.append(f"{name} could install a test-hook registry: {reason}")
            if name.endswith(".dist-info/METADATA"):
                for line in zf.read(name).decode("utf-8").splitlines():
                    if line.startswith("Requires-Dist:"):
                        requirement = re.split(r"[\s<>=!~;\[]", line.split(":", 1)[1].strip())[0]
                        if requirement.lower() in DEV_ONLY:
                            problems.append(f"production dependency on dev-only {requirement}")
    return problems


def check_dockerfile(text: str) -> list[str]:
    problems: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.upper().startswith(("COPY", "ADD")) and "--from=" not in stripped:
            sources = stripped.split()[1:-1]
            for source in sources:
                if source.startswith("--"):
                    continue
                if (
                    "testhooks" in source
                    or "tests" in source
                    or source in {".", "backend", "backend/"}
                ):
                    problems.append(f"Dockerfile copies {source} into the image")
    return problems


def main() -> int:
    problems: list[str] = []
    with tempfile.TemporaryDirectory() as out:
        subprocess.run(["uv", "build", "--wheel", "--out-dir", out], cwd=BACKEND, check=True)
        wheels = list(Path(out).glob("*.whl"))
        if len(wheels) != 1:
            print(f"expected one wheel, found {len(wheels)}")
            return 1
        problems += check_wheel(wheels[0])
    problems += check_dockerfile(DOCKERFILE.read_text(encoding="utf-8"))
    for problem in problems:
        print(f"production build check: {problem}")
    if problems:
        return 1
    print("production build check: no test hooks or test code in the production build")
    return 0


if __name__ == "__main__":
    sys.exit(main())
