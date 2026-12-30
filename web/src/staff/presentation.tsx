import type { Detail, Schema, Summary } from "./policy";

export function Flags({ row }: { row: Summary }) {
  return (
    <>
      {row.placeholder && <strong className="warn">Placeholder — unreviewed </strong>}
      {row.synthetic && <strong className="warn">Synthetic </strong>}
    </>
  );
}

export function time(at?: string) {
  if (!at || !Number.isFinite(Date.parse(at))) return "Time unavailable";
  return new Date(at).toLocaleString("en-GB", {
    timeZone: "UTC", day: "numeric", month: "short", year: "numeric",
    hour: "2-digit", minute: "2-digit",
  }) + " UTC";
}

export function coverage(card: Detail, hold: Schema["HoldRecord"]) {
  const named = hold.versions.map((id) => card.versions.find((v) => v.version_id === id)?.version);
  const numbers = hold.scope === "all" ? [...card.versions.map((v) => v.version), ...named] : named;
  const versions = [...new Set(numbers)].sort((a, b) => Number(a) - Number(b));
  return (hold.scope === "all" ? "All versions, including future versions. " : "") +
    "Versions covered · " + (versions.map((v) => v ?? "Unknown").join(", ") || "None listed");
}

export function ApprovalBlock({ card, clinical, assigned }: {
  card: Detail;
  clinical: boolean;
  assigned: boolean;
}) {
  const s = card.summary;
  if (s.state !== "in_review") return null;
  if (s.placeholder || s.synthetic)
    return <p className="warn">Test or placeholder cards cannot be approved.</p>;
  if (!clinical || !assigned)
    return <p>A clinical reviewer assigned to class {s.content_class} is needed.
      {clinical && " This class is outside your review assignment."}</p>;
  if (!card.actions.includes("approve"))
    return <p>Approval is unavailable. The server has not offered this action.</p>;
  return null;
}

export function answerRule(card: Detail, condition: Schema["Condition"]) {
  const question = card.questions.find((q) =>
    q.summary.version_id === condition.question_version_id &&
    q.fields.fact?.fact_version_id === condition.fact_version_id);
  const { operator, value } = condition;
  if (operator === "exists") return { rule: "Matches when an answer is present", labels: [] };
  const label = (answer: string | number | boolean | null) => {
    const option = question?.fields.options?.find((o) => o.value === answer);
    if (option) return option.label;
    if (typeof answer === "number") return String(answer);
    if (typeof answer === "boolean") return answer ? "Yes" : "No";
    return "Answer label unavailable";
  };
  const rule = {
    eq: "Matches the answer",
    in: "Matches any of these answers",
    gte: "Matches answers at or above",
    lte: "Matches answers at or below",
  };
  return { rule: rule[operator], labels: Array.isArray(value) ? value.map(label) : [label(value)] };
}
