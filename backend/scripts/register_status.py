"""Register status from run records only (IR-12; proposal P2 option 1).

Reads the committed run records under run-records/ and writes
run-records/register-status.md: one row for every criterion in
docs/spec/build-order.md section 5, with its status and its evidence.
docs/spec/ is read, never written.

Which records count (review findings F6, m1; pipeline audit finding 5.3):
only records committed at HEAD under run-records/, read from git's committed
blobs (`git ls-tree`, `git cat-file`), never from working files, so local
edits and staged files are not evidence. run-records/out/ (local and CI test
output, ignored by git) is skipped, and so is any record whose build_id
contains "+uncommitted" (a run from a dirty tree) or is "unknown" (git could
not name the commit).

One tested build (audit finding 5.2): results are bound to one build, the
same build_id and configuration_hash. By default that is the build of the
newest counted record; `--build BUILD_ID` binds another commit. Records of
other builds are listed but never counted, and a criterion whose evidence
lies partly or wholly in another build is shown as such.

Rules (audit finding 5.1): a criterion is `executed-passed` only when every
scenario that covers it (docs/spec/verification.md section 3) has a complete
passing record in the bound build. Any failing record, complete or partial,
of a covering scenario in the bound build makes it `executed-failed`: a
failure always wins. Otherwise the criterion keeps its build-order status
("specified").

Evidence (audit finding 5.4), so that no criterion is silently "specified":
- complete: every covering scenario passed completely in the bound build;
- failed: a covering scenario failed in the bound build;
- mixed-builds: some evidence is in the bound build, and some covering
  scenario was recorded only in another build;
- other-build: covering scenarios were recorded, but only in other builds;
- partial: some covering scenarios passed, or passed partially, in the bound
  build, and the rest have no record or only partial records;
- missing: no covering scenario has any record;
- unmapped: no scenario in verification.md covers the criterion.

Run: `make register-status`.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
VERIFICATION = REPO / "docs" / "spec" / "verification.md"
BUILD_ORDER = REPO / "docs" / "spec" / "build-order.md"
RECORDS = REPO / "run-records"
OUTPUT = RECORDS / "register-status.md"

_ROW = re.compile(r"^\| (TS-\d\d) \| ([^|]*) \|", re.MULTILINE)
EN_DASH = chr(0x2013)  # the specification writes ranges as F03-AC30<en dash>AC33
REGISTER_HEADING = "## 5. Acceptance-criteria register"
# | Criterion | Requirement | Task | First slice | Depends on | Verification | Status |
_REGISTER_ROW = re.compile(
    r"^\| (F0\d-AC\d+) \|[^|]*\| ([^|]*) \| ([^|]*) \|[^|]*\|[^|]*\| ([^|]*) \|$",
    re.MULTILINE,
)
NONE = chr(0x2014)  # em dash, as the specification writes an empty cell

PASSED = "executed-passed"
FAILED = "executed-failed"


def _expand(cell: str) -> list[str]:
    """'F03-AC30<en dash>AC33, AC38' -> F03-AC30, F03-AC31, F03-AC32, F03-AC33, F03-AC38."""
    ids: list[str] = []
    flow: str | None = None
    for token in (t.strip() for t in cell.split(",")):
        m = re.fullmatch(rf"(?:(F0\d)-)?AC(\d+)(?:{EN_DASH}AC(\d+))?", token)
        if m is None:
            continue
        flow = m.group(1) or flow
        if flow is None:
            continue
        first = int(m.group(2))
        last = int(m.group(3)) if m.group(3) else first
        ids += [f"{flow}-AC{n:02d}" for n in range(first, last + 1)]
    return ids


def scenario_criteria() -> dict[str, list[str]]:
    text = VERIFICATION.read_text(encoding="utf-8")
    return {m.group(1): _expand(m.group(2)) for m in _ROW.finditer(text)}


@dataclass(frozen=True)
class RegisterRow:
    task: str
    first_slice: str
    status: str


def register_criteria() -> dict[str, RegisterRow]:
    """Every criterion in build-order section 5, with its task, slice and status."""
    text = BUILD_ORDER.read_text(encoding="utf-8")
    section = text.split(REGISTER_HEADING, 1)[1]
    return {
        m.group(1): RegisterRow(m.group(2).strip(), m.group(3).strip(), m.group(4).strip())
        for m in _REGISTER_ROW.finditer(section)
    }


# --- Evidence ----------------------------------------------------------------

Build = tuple[str, str]  # (build_id, configuration_hash): one tested build


def _build(record: dict[str, Any]) -> Build:
    return str(record["build_id"]), str(record.get("configuration_hash", ""))


def bound_build(records: list[dict[str, Any]], build_id: str | None = None) -> Build | None:
    """The one build results are bound to: that of the newest record (of
    build_id, if given). None if there is no such record."""
    candidates = [r for r in records if build_id is None or str(r["build_id"]) == build_id]
    if not candidates:
        return None
    return _build(max(candidates, key=lambda r: (str(r["date"]), _build(r))))


@dataclass(frozen=True)
class ScenarioEvidence:
    scenario: str
    state: str  # passed | failed | partial | other-build | missing
    date: str  # of the deciding record in the bound build; "" if none


def scenario_evidence(
    scenario: str, records: list[dict[str, Any]], build: Build | None
) -> ScenarioEvidence:
    own = [r for r in records if str(r["scenario"]) == scenario]
    in_build = [r for r in own if _build(r) == build]
    failed = [r for r in in_build if r["result"] != "pass"]
    passed = [r for r in in_build if r["result"] == "pass" and r.get("complete", False)]
    for state, chosen in (("failed", failed), ("passed", passed), ("partial", in_build)):
        if chosen:
            return ScenarioEvidence(scenario, state, max(str(r["date"]) for r in chosen))
    return ScenarioEvidence(scenario, "other-build" if own else "missing", "")


@dataclass(frozen=True)
class CriterionEvidence:
    criterion: str
    status: str | None  # executed-passed, executed-failed, or None (unchanged)
    evidence: str
    scenarios: tuple[ScenarioEvidence, ...]

    def deciding(self) -> tuple[ScenarioEvidence, ...]:
        if self.status == FAILED:
            return tuple(s for s in self.scenarios if s.state == "failed")
        return self.scenarios


def _criterion(criterion: str, scenarios: tuple[ScenarioEvidence, ...]) -> CriterionEvidence:
    states = {s.state for s in scenarios}
    if not scenarios:
        return CriterionEvidence(criterion, None, "unmapped", scenarios)
    if "failed" in states:
        return CriterionEvidence(criterion, FAILED, "failed", scenarios)
    if states == {"passed"}:
        return CriterionEvidence(criterion, PASSED, "complete", scenarios)
    in_build = states & {"passed", "partial"}
    if "other-build" in states:
        evidence = "mixed-builds" if in_build else "other-build"
    else:
        evidence = "partial" if in_build else "missing"
    return CriterionEvidence(criterion, None, evidence, scenarios)


def evidence(
    records: list[dict[str, Any]],
    table: dict[str, list[str]],
    criteria: list[str] | None = None,
    build_id: str | None = None,
) -> dict[str, CriterionEvidence]:
    """Evidence for every criterion in criteria (default: those the table maps),
    from the records of one bound build."""
    build = bound_build(records, build_id)
    covering: dict[str, list[str]] = {}
    for scenario, ids in sorted(table.items()):
        for criterion in ids:
            covering.setdefault(criterion, []).append(scenario)
    wanted = sorted(set(criteria if criteria is not None else covering))
    cache = {s: scenario_evidence(s, records, build) for s in table}
    return {c: _criterion(c, tuple(cache[s] for s in covering.get(c, []))) for c in wanted}


def statuses(
    records: list[dict[str, Any]],
    table: dict[str, list[str]],
    build_id: str | None = None,
) -> dict[str, dict[str, str]]:
    """The criteria whose register status the bound build's records change."""
    build = bound_build(records, build_id)
    out: dict[str, dict[str, str]] = {}
    for criterion, ev in evidence(records, table, build_id=build_id).items():
        if ev.status is None or build is None:
            continue
        deciding = ev.deciding()
        out[criterion] = {
            "status": ev.status,
            "scenario": ", ".join(s.scenario for s in deciding),
            "date": max(s.date for s in deciding),
            "build_id": build[0],
        }
    return out


# --- Committed records -------------------------------------------------------

FOLDER = "run-records"
OUT_DIR = "out"  # run-records/out/: test output, never evidence
UNCOMMITTED = "+uncommitted"
UNKNOWN_BUILD = "unknown"
_BLOB_MODES = ("100644", "100755")  # regular files; never links or submodules


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, check=False)


def _committed_blobs(repo: Path, folder: str) -> list[tuple[str, str]]:
    """(path relative to repo, blob id) of the regular files committed at HEAD
    under folder. Empty if the repository has no commit yet."""
    if _git(repo, "rev-parse", "--verify", "--quiet", "HEAD^{commit}").returncode != 0:
        return []
    listing = _git(repo, "ls-tree", "-r", "-z", "--full-tree", "HEAD", "--", folder)
    if listing.returncode != 0:
        raise RuntimeError(f"git ls-tree failed: {listing.stderr.decode(errors='replace')}")
    out: list[tuple[str, str]] = []
    for entry in listing.stdout.decode("utf-8").split("\0"):
        if not entry:
            continue
        meta, path = entry.split("\t", 1)
        mode, kind, oid = meta.split()
        if kind == "blob" and mode in _BLOB_MODES:
            out.append((path, oid))
    return sorted(out)


def _blob_text(repo: Path, oid: str) -> str:
    blob = _git(repo, "cat-file", "blob", oid)
    if blob.returncode != 0:
        raise RuntimeError(f"git cat-file failed for {oid}")
    return blob.stdout.decode("utf-8")


def committed_records(repo: Path, folder: str = FOLDER) -> list[dict[str, Any]]:
    """The run records committed at HEAD under repo/folder that are evidence,
    read from the committed blobs."""
    out: list[dict[str, Any]] = []
    for name, oid in _committed_blobs(repo, folder):
        parts = Path(name).parts
        if len(parts) > 1 and parts[1] == OUT_DIR:
            continue
        if not re.fullmatch(r"TS-.*\.json", parts[-1]):
            continue
        record = json.loads(_blob_text(repo, oid))
        build_id = str(record.get("build_id", ""))
        if UNCOMMITTED in build_id or build_id == UNKNOWN_BUILD:
            continue
        out.append(record)
    return out


# --- Output ------------------------------------------------------------------

EVIDENCE_ORDER = (
    "complete",
    "failed",
    "mixed-builds",
    "other-build",
    "partial",
    "missing",
    "unmapped",
)


def _short(build: Build) -> str:
    return f"`{build[0]}`, configuration `{build[1] or NONE}`"


def render(
    records: list[dict[str, Any]],
    table: dict[str, list[str]],
    register: dict[str, RegisterRow],
    build_id: str | None = None,
) -> list[str]:
    build = bound_build(records, build_id)
    criteria = sorted(set(register) | {c for ids in table.values() for c in ids})
    rows = evidence(records, table, criteria, build_id)
    counted = [r for r in records if _build(r) == build]
    others = Counter(_build(r) for r in records if _build(r) != build)

    lines = [
        "# Register status from run records",
        "",
        "Generated by `make register-status` from the run records committed under",
        "`run-records/` (IR-12). `docs/spec/` is read, never written. Every criterion in",
        "`docs/spec/build-order.md` section 5 has a row.",
        "",
    ]
    if build is None:
        lines.append("Bound build: none (no counted committed run record).")
    else:
        lines.append(f"Bound build: {_short(build)}; {len(counted)} records counted.")
    if others:
        lines += ["", "Records of other builds, listed but never counted:"]
        lines += [f"- {_short(b)}: {n} records" for b, n in sorted(others.items())]
    lines += [
        "",
        "A criterion is `executed-passed` only when every scenario that covers it has a",
        "complete passing record in the bound build; any failing record of a covering",
        "scenario in the bound build makes it `executed-failed`. Otherwise it keeps its",
        "build-order status, and the Evidence column says why.",
        "",
        "Evidence: "
        + ", ".join(
            f"{e} {sum(1 for r in rows.values() if r.evidence == e)}" for e in EVIDENCE_ORDER
        ),
        "",
        "| Criterion | Task | First slice | Status | Evidence | Scenarios | Record date |",
        "|---|---|---|---|---|---|---|",
    ]
    for criterion, ev in rows.items():
        reg = register.get(criterion, RegisterRow(NONE, NONE, "not in build-order section 5"))
        status = ev.status or reg.status
        scenarios = "; ".join(f"{s.scenario} {s.state}" for s in ev.scenarios) or NONE
        dates = [s.date for s in ev.deciding() if s.date]
        date = max(dates) if dates else NONE
        cells = [criterion, reg.task, reg.first_slice, status, ev.evidence, scenarios, date]
        lines.append("| " + " | ".join(cells) + " |")
    return lines


def main(build_id: str | None = None) -> int:
    records = committed_records(REPO)
    register = register_criteria()
    lines = render(records, scenario_criteria(), register, build_id)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    changed = statuses(records, scenario_criteria(), build_id)
    print(
        f"register status: {len(register)} criteria, {len(changed)} changed by "
        f"{len(records)} committed records -> {OUTPUT}"
    )
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--build", help="bind results to this build_id (commit)")
    sys.exit(main(parser.parse_args().build))
