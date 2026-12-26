"""Run every evalset and write the report (T5).

No provider is chosen yet, so the run uses FakeLLM and is a harness self-test,
never evidence (AGENTS.md section 9).

Run from backend/: `uv run python scripts/run_eval.py <report.json>`.
"""

from __future__ import annotations

from collections.abc import Sequence


def main(argv: Sequence[str] | None = None) -> int:
    raise NotImplementedError


if __name__ == "__main__":
    raise SystemExit(main())
