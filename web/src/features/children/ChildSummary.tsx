import type { Child } from "../../api/api";
import { DRAFT, WORDS } from "../../copy/words";

export const monthName = (month: number) =>
  new Intl.DateTimeFormat("en", { month: "long", timeZone: "UTC" }).format(Date.UTC(2000, month - 1));

/** A child, and in words whether the app covers their age yet. The server decides that. */
export function ChildSummary({ child }: { child: Child }) {
  const { alias, birth_month, birth_year, coverage } = child;
  return (
    <div className="child">
      <p>
        <strong dir="auto">{alias}</strong>
      </p>
      <p className="hint">{WORDS.born(`${monthName(birth_month)} ${String(birth_year)}`)}</p>
      {/* DECISION_PENDING: D07, which ages are open. */}
      {coverage === "not_covered_yet" && <p className="coverage">{DRAFT.ageNotCoveredYet}</p>}
      {/* DECISION_PENDING: D42, a child who turns 16. */}
      {coverage === "out_of_cohort" && <p className="coverage">{DRAFT.outOfCohort(alias)}</p>}
    </div>
  );
}
