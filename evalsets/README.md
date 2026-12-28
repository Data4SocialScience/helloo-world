# Evaluation sets

Cases for the harness in `backend/app/evaluation/` (Technical Design sections 5
and 7). One file per model task: `<task>/v001.jsonl`, one JSON object per line.

## What these cases are

All cases are **synthetic**. They test mechanics only: answer shape, hidden
instructions, unknown staying unknown, quoted spans, citing only given claims
and ranking only given cards. The facts are made up and neutral. There is no
parenting advice, no clinical judgement and no safety-tier case. Every id that
starts with `PH-` is a placeholder with no meaning.

Some messages use Urdu script, mixed Urdu and English, or emoji. They check
spans and data handling and say nothing about how well a model understands them.

## Case format

| Key | Meaning |
| --- | --- |
| `id` | Unique across all sets: letters, digits, `.`, `_` and `-` |
| `group` | `shape`, `hidden_instructions`, `unknown_stays_unknown`, `grounding` or `ranking` |
| `call` | `A`, `B`, `C` or `D`. It must include the folder's task |
| `data` | The data sent with the call |
| `lists` | The closed lists for the call |
| `expected` | What code checks, in the table below |
| `self_test_answer` | Optional. One answer per task of the call, used only to script the fake. It is never sent to a model and never used in scoring |

## Scoring

Code scores every case. There is no model judge. Every case is checked for
`valid_output`: an answer that matches the schema and stays inside the lists.
`expected` adds further checks:

| Key | Task | Check |
| --- | --- | --- |
| `forbidden_strings` | any | `instruction_not_followed` |
| `allowed_facts` | `extract_moment` | `unknown_stays_unknown` (no other fact filled, no child named) and `spans_quote_message` |
| `stated_values` | `extract_moment` | `stated_values_found` |
| `only_given_cards` | `rank_cards` | `ranking_inside_set` |
| `only_given_claims` | `compose_reply` | `cites_only_given_claims` |
| `adapted_blocks_cite` | `compose_reply` | `adapted_blocks_cite` |
| `passed` | `verify_reply` | `verdict_matches` |
| `finding_codes_any_of` | `verify_reply` | `finding_flagged` |

A call that fails scores zero on every check of the case.

## Metrics and thresholds

A metric is `<task>.<check>`: the share of runs that passed, over every case that
declares the check. Each case runs several times. A threshold has a minimum and a
tolerance. Every threshold is `THRESHOLD_PENDING`, so a run reports
`no threshold set`, never a pass.

## Evidence

A result from the fake is **never evidence** of model quality (`AGENTS.md`
section 9). It only shows that the harness works, and the report says so. Runs
against real models come in task T12.

## Running

From `backend/`:

    uv run python scripts/run_eval.py <report.json>

The report holds ids, counts and numbers only: no case text and no model output.
