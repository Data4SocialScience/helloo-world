# Prompts

One file per model task: `<task>/vNNN.md`. Technical Design section 5.

## File format

A header between two `---` lines, then the instructions:

| Header | Meaning |
| --- | --- |
| `task` | The task name, the same as the folder |
| `version` | `vNNN`, the same as the file name |
| `schema_version` | Version of the task's output schema in `backend/app/llm/` |
| `status` | `PLACEHOLDER_UNREVIEWED` until a reviewer has supplied every rule |

A file holds instructions only. It has no slot for data: parent text and stored
fields are sent separately, as one JSON data block. For that reason the body
uses no braces.

## Versions

A version is never edited. Every change, however small, is a new file with the
next number. The highest version listed in the manifest is the one used.

## Manifest

`manifest.json` lists every prompt file with its SHA-256, over the bytes in the
repository (LF line endings). A missing, unlisted or changed file stops the
prompts from loading. A change to the hash of an existing version must be
rejected in review.

## Placeholders

A prompt is a placeholder if its status is not `REVIEWED` or it contains a
`[REVIEWER_RULE: ...]`, `[REVIEWER_COPY: ...]`, `[POLICY_COPY: ...]` or
`PLACEHOLDER_UNREVIEWED` marker.
When placeholders are not allowed, the loader refuses it (AGENTS.md section 3).

## What never goes in a prompt

No parenting advice (advice comes only from reviewed content) and no safety or
clinical wording that the reviewer has not supplied.
