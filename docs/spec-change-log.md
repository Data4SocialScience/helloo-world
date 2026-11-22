# Specification change log

Baseline: flow specification Revision 6, 19 November 2026 (frozen). Defects found during the build are logged here instead of starting a new revision. An entry changes the specification only once its approver signs it off.

| Date | File and ID | What is wrong | Proposed fix | Raised by | Approver | Status |
|---|---|---|---|---|---|---|
| 2026-11-19 | `docs/spec/tools/generate_register.py`; `docs/spec/tools/validate_package.py` | On Windows the generator read files with the system code page, misread `§`, and crashed, so the validator reported "Register drift" and exited 1. The validator also built file paths with `\` and skipped the anchor checks on Windows | Read and write UTF-8 explicitly in both tools; force UTF-8 output; normalise paths to `/`; add `.gitattributes` keeping LF. Specification text unchanged. Verified with encoding warnings as errors, and with a forced cp1252 code page and CRLF files: old tools crash, fixed tools pass | Coding agent (bootstrap); fixed by the specification author | Founder | Applied; confirmed by the founder on 2026-11-22 |
