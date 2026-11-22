"""Production build check (IR-04): test hooks and test code are absent.

Builds the production wheel with uv and fails if it contains anything but the
`app` package and its metadata, if any module in it imports the test-hook
package, if any module other than `app/hooks.py` calls `install(` (only the
test-only package may install a hook registry, so every checkpoint stays a
no-op in production), or if it depends on a development-only package. Also
checks that the production Dockerfile copies only the `app` package.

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
DEV_ONLY = {"pytest", "httpx", "ruff", "mypy", "openapi-spec-validator"}
_IMPORTS_HOOKS = re.compile(r"^\s*(from|import)\s+testhooks\b", re.MULTILINE)
HOOKS_MODULE = "app/hooks.py"


def calls_install(source: str) -> bool:
    """True if the source calls a function or method named `install`."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return True  # cannot be checked: fail closed
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            if (isinstance(func, ast.Name) and func.id == "install") or (
                isinstance(func, ast.Attribute) and func.attr == "install"
            ):
                return True
    return False


def check_wheel(wheel: Path) -> list[str]:
    problems: list[str] = []
    with zipfile.ZipFile(wheel) as zf:
        for name in zf.namelist():
            top = name.split("/", 1)[0]
            if top != "app" and not top.endswith(".dist-info"):
                problems.append(f"wheel contains {name}, outside the app package")
            if "testhooks" in name:
                problems.append(f"wheel contains test-hook file {name}")
            if name.endswith(".py") and top == "app":
                source = zf.read(name).decode("utf-8", errors="replace")
                if _IMPORTS_HOOKS.search(source):
                    problems.append(f"{name} imports the test-hook package")
                if name != HOOKS_MODULE and calls_install(source):
                    problems.append(f"{name} calls install( (test-hook registry)")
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
