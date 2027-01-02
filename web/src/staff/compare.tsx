import type { Detail, Schema } from "./policy";
import { answerRule } from "./presentation";

type Fields = Record<string, unknown>;
const names: Record<string, string> = {
  wording: "Wording",
  locked: "Must stay word for word",
  kind: "Type",
  uses_disclosure: "Uses a disclosure",
  evidence: "Evidence",
  variant: "Variant",
  source_version_id: "Source version",
  rights_revision: "Rights record",
  fact_version_id: "Fact definition",
  question_version_id: "Linked question",
  situation_version_id: "Situation version",
  goal_template_version_id: "Goal template",
  plain_words: "Description",
  operator: "Matching rule",
  value: "Required answer",
  conditions: "Conditions",
  position: "Reading order",
  hash: "Record fingerprint",
};
function title(field: string) {
  const label = field.replaceAll("_", " ");
  return names[field] ?? label.charAt(0).toUpperCase() + label.slice(1);
}

function items(card: Detail) {
  const { claims, conditions, variants, ...fields } = card.fields;
  const rows = new Map<string, { name: string; data: Fields }>();
  function add(key: string, name: string, data: Fields) {
    rows.set(key, { name, data });
  }
  claims.forEach(({ number, ...claim }, i) => {
    add("statement" + String(number), "Statement " + String(number), { ...claim, position: i + 1 });
  });
  for (const condition of conditions) {
    const { number, operator, value, ...fields } = condition;
    const { rule, labels } = answerRule(card, condition);
    add("condition" + String(number), "Condition " + String(number), {
      ...fields,
      matching_rule: rule,
      required_answer: Array.isArray(value) ? labels : labels[0],
      rule_codes: { operator, value },
    });
  }
  for (const v of variants) {
    const lines = v.conditions.map((n) => {
      const condition = conditions.find((c) => c.number === n);
      return "Condition " + String(n) + " · " + (condition?.plain_words ?? "Unavailable");
    });
    add("variant" + v.variant, "Variant · " + v.variant.replaceAll("_", " "), { conditions: lines });
  }
  // Pointers describe where a source is used. The statement itself shows the change.
  for (const source of card.sources) {
    const record: Fields = { ...source };
    delete record.evidence_pointers;
    add("source" + source.source_version_id, "Source · " + source.citation, record);
  }
  for (const q of card.questions)
    add("question" + q.summary.version_id, "Question · " + q.summary.key, {
      version: q.summary.version,
      state: q.summary.state,
      hash: q.summary.hash,
      ...q.fields,
    });
  if (card.situation) add("situation", "Situation", card.situation);
  for (const [key, value] of Object.entries(fields)) add("field" + key, title(key), { [key]: value });
  return rows;
}

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);
// Consume matches once so a repeated entry cannot hide a removal.
function difference<T>(from: T[], to: T[]) {
  const remaining = [...to];
  return from.filter((entry) => {
    const index = remaining.findIndex((other) => same(entry, other));
    if (index < 0) return true;
    remaining.splice(index, 1);
    return false;
  });
}

function Lines({ label, values }: { label: string; values: unknown[] }) {
  return (
    <div>
      <strong>{label}</strong>
      {!values.length ? (
        <p>None</p>
      ) : (
        <ul>
          {values.map((value, index) => (
            <li key={index} className="change">
              {value && typeof value === "object" ? (
                <Differences before={{}} after={value as Fields} />
              ) : (
                String(value)
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function ListChanges({ before, after }: { before: unknown[]; after: unknown[] }) {
  const removed = difference(before, after);
  const added = difference(after, before);
  return removed.length || added.length ? (
    <div className="pair">
      <Lines label="Removed" values={removed} />
      <Lines label="Added" values={added} />
    </div>
  ) : (
    <div className="pair">
      <Lines label="Previous order" values={before} />
      <Lines label="New order" values={after} />
    </div>
  );
}

function safetyRemovals(previous: Schema["CardFields"], current: Schema["CardFields"]) {
  const lines = [
    ...difference(previous.red_flags, current.red_flags).map((s) => "Red flag · " + s),
    ...difference(previous.exclusions, current.exclusions).map((s) => "Exclusion · " + s),
  ];
  for (const claim of previous.claims) {
    if (claim.kind !== "caution" && claim.kind !== "exclusion") continue;
    const next = current.claims.find((c) => c.number === claim.number);
    if (next?.kind !== claim.kind || next.wording !== claim.wording)
      lines.push("Statement " + String(claim.number) + " · Previous " + claim.kind + " · " + claim.wording);
  }
  for (const condition of previous.conditions) {
    if (condition.kind !== "safety_critical" && !condition.exclusion) continue;
    const next = current.conditions.find((c) => c.number === condition.number);
    if (
      next?.kind !== condition.kind ||
      next.exclusion !== condition.exclusion ||
      next.plain_words !== condition.plain_words ||
      next.operator !== condition.operator ||
      next.question_version_id !== condition.question_version_id ||
      next.fact_version_id !== condition.fact_version_id ||
      next.caution_claim !== condition.caution_claim ||
      JSON.stringify(next.value) !== JSON.stringify(condition.value)
    )
      lines.push("Condition " + String(condition.number) + " · " + condition.plain_words);
  }
  return lines;
}

function SummaryValue({ field, value }: { field: string; value: unknown }) {
  if (value === undefined) return <>None</>;
  if (typeof value === "boolean") return <>{value ? "Yes" : "No"}</>;
  if (typeof value === "number") return <>{value}</>;
  if (typeof value === "string" && !/(?:_id|hash|revision|operator|value|key|code)$/.test(field)) {
    return <>{["kind", "variant", "state"].includes(field) ? value.replaceAll("_", " ") : value}</>;
  }
  return (
    <details>
      <summary>{title(field)} details</summary>
      {JSON.stringify(value, null, 2)}
    </details>
  );
}

function Differences({ before, after }: { before: Fields; after: Fields }) {
  const keys = [...new Set([...Object.keys(before), ...Object.keys(after)])];
  return keys
    .filter((k) => !same(before[k], after[k]))
    .map((field) => {
      const left = before[field];
      const right = after[field];
      const nested = (v: unknown): v is Fields => !!v && typeof v === "object" && !Array.isArray(v);
      if (field === "rule_codes")
        return (
          <details key={field}>
            <summary>Matching rule codes</summary>
            Before {JSON.stringify(left)} · Now {JSON.stringify(right)}
          </details>
        );
      return (
        <div key={field}>
          <b>{title(field)}</b>
          {Array.isArray(left) || Array.isArray(right) ? (
            <ListChanges before={Array.isArray(left) ? left : []} after={Array.isArray(right) ? right : []} />
          ) : nested(left) || nested(right) ? (
            <Differences before={nested(left) ? left : {}} after={nested(right) ? right : {}} />
          ) : (
            <div className="pair">
              <div>
                Before
                <div className="change">
                  <SummaryValue field={field} value={left} />
                </div>
              </div>
              <div>
                Now
                <div className="change">
                  <SummaryValue field={field} value={right} />
                </div>
              </div>
            </div>
          )}
        </div>
      );
    });
}

export function Changes({ older, card }: { older: Detail; card: Detail }) {
  const removed = safetyRemovals(older.fields, card.fields);
  const before = items(older);
  const after = items(card);
  const keys = [...new Set([...before.keys(), ...after.keys()])];
  const changes = keys.flatMap((key) => {
    const a = before.get(key);
    const b = after.get(key);
    if (same(a?.data, b?.data)) return [];
    return [
      {
        key,
        name: b?.name ?? a?.name,
        kind: !a ? "Added" : !b ? "Removed" : "Changed",
        before: a?.data ?? {},
        after: b?.data ?? {},
      },
    ];
  });
  return (
    <>
      {removed.length > 0 && (
        <aside className="warn safety-removals">
          <h3>Safety removals</h3>
          <p>Check these earlier lines first. They were removed or replaced.</p>
          <ul>
            {removed.map((line, i) => (
              <li className="change" key={i}>
                {line}
              </li>
            ))}
          </ul>
        </aside>
      )}
      <p>
        Version {older.summary.version} → {card.summary.version} · Sections
      </p>
      <p>
        {["Added", "Removed", "Changed", "Unchanged"]
          .flatMap((kind) => {
            const count =
              kind === "Unchanged"
                ? keys.length - changes.length
                : changes.filter((item) => item.kind === kind).length;
            return count ? [kind + " " + String(count)] : [];
          })
          .join(" · ")}
      </p>
      <p className="hint">Earlier submissions within one version aren’t available. Check the whole card.</p>
      {changes.map((item) => (
        <article key={item.key}>
          <h3>
            {item.name} · {item.kind}
          </h3>
          <Differences before={item.before} after={item.after} />
        </article>
      ))}
    </>
  );
}
