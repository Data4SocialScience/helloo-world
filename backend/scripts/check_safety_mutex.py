"""IR-03 lexical guard for state.py only. Assumes trusted primitive values,
standard containers and plain data attributes. Cannot prove runtime types,
descriptors on allowlisted fields or side effects behind a rebound name.
"""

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


_FIELDS = {
    "self._lock",
    "self._generation",
    "self._changing",
    "self._uncertain",
    "self._version",
    "self._snapshot",
    "self._key",
    "self._boot",
    "self._epoch",
    "self._urgent",
    "self._pending",
    "self._offline",
    "self._changed",
    "self._items",
    "value.version",
    "committed.version",
    "committed.mode",
    "token.family",
    "token.mark",
}
_NAMES = {
    "self",
    "generation",
    "value",
    "UNKNOWN",
    "committed",
    "tier",
    "event",
    "codes",
    "admitted",
    "conversation",
    "hit",
    "signal",
    "previous",
    "changed",
    "token",
    "key",
    "candidate",
    "existing",
    "Admission",
    "Detection",
    "RuntimeError",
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
                    node,
                    ast.Await
                    | ast.Yield
                    | ast.YieldFrom
                    | ast.Import
                    | ast.ImportFrom
                    | ast.For
                    | ast.AsyncFor
                    | ast.While
                    | ast.ListComp
                    | ast.SetComp
                    | ast.DictComp
                    | ast.GeneratorExp
                    | ast.AsyncWith
                    | ast.Lambda
                    | ast.Starred
                    | ast.FunctionDef
                    | ast.ClassDef,
                ):
                    errors.add(node.lineno)
                if isinstance(node, ast.Attribute) and ast.unparse(node) not in _FIELDS | _ALLOWED:
                    errors.add(node.lineno)
                if isinstance(node, ast.Name) and node.id not in _NAMES:
                    errors.add(node.lineno)
                if isinstance(node, ast.Subscript) and not (
                    isinstance(node.ctx, ast.Store) and ast.unparse(node) == "self._pending[event]"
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
