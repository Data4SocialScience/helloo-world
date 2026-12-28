"""IR-03. Restrict state.py to lexical mutexes and known memory operations."""

import ast
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "app/safety/state.py"
_ALLOWED = {
    "Admission",
    "Detection",
    "RuntimeError",
    "self._pending.pop",
    "self._offline.add",
    "self._offline.discard",
    "self._items.get",
    "self._items.setdefault",
}


def violations(source: str) -> list[int]:
    tree = ast.parse(source)
    errors = set[int]()
    locks = set[ast.expr]()
    for block in ast.walk(tree):
        if isinstance(block, ast.With):
            guard = block.items[0].context_expr
            if len(block.items) != 1 or ast.unparse(guard) != "self._lock":
                errors.add(block.lineno)
            locks.add(guard)
            for node in ast.walk(block):
                if isinstance(
                    node, ast.Await | ast.Yield | ast.YieldFrom | ast.Import | ast.ImportFrom
                ):
                    errors.add(node.lineno)
                if isinstance(node, ast.Call) and ast.unparse(node.func) not in _ALLOWED:
                    errors.add(node.lineno)
    for ref in ast.walk(tree):
        if (
            isinstance(ref, ast.Attribute)
            and ref.attr == "_lock"
            and isinstance(ref.ctx, ast.Load)
            and ref not in locks
        ):
            errors.add(ref.lineno)
    return sorted(errors) if locks else [0]


if __name__ == "__main__":
    if bad := violations(SOURCE.read_text(encoding="utf-8")):
        raise SystemExit(f"IR-03: check mutex operations at lines {bad}")
