"""Run every evalset and write the report (T5).

No provider is chosen yet, so the run uses FakeLLM and is a harness self-test,
never evidence (AGENTS.md section 9).

Run from backend/: `uv run python scripts/run_eval.py <report.json>`.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from collections.abc import Sequence
from pathlib import Path

from app.core.log import log_event
from app.evaluation.cases import DEFAULT_EVALSETS_DIR, CaseError, EvalCase, load_evalsets
from app.evaluation.runner import evaluate
from app.llm.client import LLMClient
from app.llm.prompts import DEFAULT_PROMPTS_DIR, PromptError, load_prompts
from app.llm.tasks import CALL_TASKS
from testhooks.fake_llm import FakeLLM, Raw

# Harness options for a run against the fake, not service settings.
RUNS = 3
TIME_LIMIT_S = 30.0
MIN_RETRY_S = 1.0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the evalsets against FakeLLM.")
    parser.add_argument("report", type=Path, help="where to write the JSON report")
    parser.add_argument("--runs", type=int, default=RUNS, help="runs per case")
    parser.add_argument("--evalsets", type=Path, default=DEFAULT_EVALSETS_DIR)
    args = parser.parse_args(argv)
    if args.runs < 1:
        parser.error("--runs must be at least 1")

    fake = FakeLLM()

    def script(case: EvalCase) -> None:
        answers = case.self_test_answer or {}
        for task in CALL_TASKS[case.call]:
            # A missing answer is `invalid_output`, never the last case's answer.
            fake.script(task, answers.get(task, Raw("")))

    try:
        cases = load_evalsets(args.evalsets)
        prompts = load_prompts(DEFAULT_PROMPTS_DIR, allow_placeholders=True)
        report = asyncio.run(
            evaluate(
                LLMClient(fake, prompts),
                cases,
                runs=args.runs,
                time_limit_s=TIME_LIMIT_S,
                min_retry_s=MIN_RETRY_S,
                before_case=script,
            )
        )
        args.report.write_text(
            json.dumps(report.to_dict(), indent=2) + "\n", encoding="utf-8", newline="\n"
        )
    except CaseError as error:
        log_event("eval_failed", "error", reason=error.code, task=error.file, line=error.line)
        return 1
    except (PromptError, OSError) as error:
        log_event("eval_failed", "error", reason=type(error).__name__)
        return 1
    print(f"{report.label}: {report.status}; {len(cases)} cases, {args.runs} runs each")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
