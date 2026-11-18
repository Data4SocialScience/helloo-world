# Parvarish — Parenting Companion web pilot

A parenting companion for parents of children aged 5 to 15. Talk, Activities and Journey. Advice comes only from reviewed content cards. **The model proposes; code enforces.**

Status: specification complete as a baseline (Revision 6); no product code yet; **not approved for release**.

## Start here (coding agents)

1. Read `AGENTS.md`. It is the rules file. If it is not signed, finish the bootstrap below, then stop and report that it is unsigned.
2. Read `docs/SESSIONS.md` for the session roles and the loop for every task.
3. Work only on the brief in `docs/briefs/` that you are given.

## Bootstrap (run once; allowed before `AGENTS.md` is signed)

Run from this folder (`parvarish`), in this order. Skip any step already done.

1. `git init -b main`, unless `.git` already exists.
2. Move the session roles into place: create `.claude/agents/`, move every file from `setup/claude-agents/` into it, then delete the empty `setup/` folder. Claude Code loads roles only from `.claude/agents/`.
3. `git add -A`, then `git commit -m "Baseline: Revision 6 specification, agent rules and session roles"`.
4. Confirm `python3 docs/spec/tools/validate_package.py` exits 0.
5. **Remote repository:** create or push to a GitHub remote **only if the founder has given its name or URL**. Otherwise stop and ask; never create a public repository. Reviewing a pull request in its own worktree needs `origin`.
6. Report: the commit hash, the five roles found in `.claude/agents/`, the validator result, and whether `AGENTS.md` is signed.

## What only the founder can do

- Sign `AGENTS.md`. No task starts before that.
- Choose the hosting provider and sign-in service (needed before T1 ends).
- Approve contracts, schemas, reserved decisions and patches, and merge pull requests.
- Decide D46–D49 and the other release-blocking decisions in `docs/spec/decisions.md`.

## Map

| Path | What |
|---|---|
| `AGENTS.md`, `CLAUDE.md` | Rules for coding agents |
| `docs/SESSIONS.md` | Session roles: backend and frontend owners, evaluators, test runner |
| `docs/briefs/` | One brief per task, issued one at a time (T1 now) |
| `docs/blueprint.md` | Blueprint v2.1: what the product must do |
| `docs/technical-design.md` | Technical Design: how the first release is built |
| `docs/spec/` | Revision 6 flow specification, read-only, with its checker |
| `docs/spec-change-log.md` | Specification defects found during the build |
| `.github/pull_request_template.md` | Pull-request checklist |
