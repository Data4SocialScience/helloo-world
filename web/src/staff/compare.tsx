import type { Detail } from "./policy";

type Fields = Record<string, unknown>;
const names: Record<string, string> = {
  wording: "Wording", locked: "Must stay word for word", kind: "Type",
  uses_disclosure: "Uses a disclosure", evidence: "Evidence", variant: "Variant",
  source_version_id: "Source version", rights_revision: "Rights record",
  fact_version_id: "Fact definition", question_version_id: "Linked question",
  situation_version_id: "Situation version", goal_template_version_id: "Goal template",
  plain_words: "Description", operator: "Matching rule", value: "Required answer",
  conditions: "Conditions", position: "Reading order", hash: "Record fingerprint",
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
  claims.forEach(({ number, ...claim }, i) => { add("statement" + String(number), "Statement " + String(number), { ...claim, position: i + 1 }); });
  for (const { number, ...condition } of conditions)
    add("condition" + String(number), "Condition " + String(number), condition);
  for (const v of variants)
    add("variant" + v.variant, "Variant · " + v.variant.replaceAll("_", " "), { conditions: v.conditions });
  for (const source of card.sources)
    add("source" + source.source_version_id, "Source · " + source.citation, source);
  for (const q of card.questions)
    add("question" + q.summary.version_id, "Question · " + q.summary.key, {
      version: q.summary.version, state: q.summary.state, hash: q.summary.hash, ...q.fields,
    });
  if (card.situation) add("situation", "Situation", card.situation);
  for (const [key, value] of Object.entries(fields))
    add("field" + key, title(key), { [key]: value });
  return rows;
}

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);
function SummaryValue({ field, value }: { field: string; value: unknown }) {
  if (value === undefined) return <>None</>;
  if (typeof value === "boolean") return <>{value ? "Yes" : "No"}</>;
  if (typeof value === "number") return <>{value}</>;
  if (typeof value === "string" && !/(?:_id|hash|revision|operator|value|key|code)$/.test(field)) {
    return <>{["kind", "variant", "state"].includes(field) ? value.replaceAll("_", " ") : value}</>;
  }
  return <details><summary>{title(field)} details</summary>{JSON.stringify(value, null, 2)}</details>;
}

function Differences({ before, after }: { before: Fields; after: Fields }) {
  const keys = [...new Set([...Object.keys(before), ...Object.keys(after)])];
  return keys.filter((k) => !same(before[k], after[k])).map((field) => {
    const left = before[field];
    const right = after[field];
    const nested = (v: unknown): v is Fields => !!v && typeof v === "object" && !Array.isArray(v);
    return (
      <div key={field}>
        <b>{title(field)}</b>
        {nested(left) || nested(right) ? (
          <Differences before={nested(left) ? left : {}} after={nested(right) ? right : {}} />
        ) : (
          <div className="pair">
            <div>Before<div className="change"><SummaryValue field={field} value={left} /></div></div>
            <div>Now<div className="change"><SummaryValue field={field} value={right} /></div></div>
          </div>
        )}
      </div>
    );
  });
}

export function Changes({ older, card }: { older: Detail; card: Detail }) {
  const before = items(older);
  const after = items(card);
  const keys = [...new Set([...before.keys(), ...after.keys()])];
  const changes = keys.flatMap((key) => {
    const a = before.get(key);
    const b = after.get(key);
    if (same(a?.data, b?.data)) return [];
    return [{ key, name: b?.name ?? a?.name, kind: !a ? "Added" : !b ? "Removed" : "Changed",
      before: a?.data ?? {}, after: b?.data ?? {} }];
  });
  return (
    <>
      <p>Version {older.summary.version} → {card.summary.version} ·{" "}
        {["Added", "Removed", "Changed"].map((kind) =>
          kind + " " + String(changes.filter((item) => item.kind === kind).length)).join(" · ")}
        {" "}· Unchanged {keys.length - changes.length}
      </p>
      <p className="hint">Earlier submissions within one version aren’t available. Check the whole card.</p>
      {changes.map((item) => (
        <article key={item.key}>
          <h3>{item.name} · {item.kind}</h3>
          <Differences before={item.before} after={item.after} />
        </article>
      ))}
    </>
  );
}
