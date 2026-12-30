import { useState } from "react";
import { Button, SelectField } from "../ui/controls";
import { Changes } from "./compare";
import { answerRule, Flags, time } from "./presentation";
import type { Api } from "./api";
import { classes, labels, states, type Detail, type Schema, type Action } from "./policy";

const words = (value: string) => value.replaceAll("_", " ");
function conditions(card: Detail, numbers: number[] = []) {
  if (!numbers.length) return "No extra conditions";
  return numbers.map((n) => "Condition " + String(n) + " · " +
    (card.fields.conditions.find((c) => c.number === n)?.plain_words ?? "Unavailable")).join(" · ");
}

function historyLabel(action: string) {
  if (Object.hasOwn(labels, action)) return labels[action as Action];
  if (action === "submit") return "Submitted for review";
  if (action === "create") return "Created";
  if (action === "save") return "Saved draft";
  if (action === "expire") return "Expired";
  return "Other recorded change";
}
function Evidence({ card, link }: { card: Detail; link?: Schema["EvidenceLink"] }) {
  const source = card.sources.find((s) => s.source_version_id === link?.source_version_id);
  if (!link || !source) return <p className="warn">Source unavailable</p>;
  return (
    <div className="source">
      <strong>{source.citation}</strong>
      <blockquote>{link.passage}</blockquote>
      <p>
        {link.location} · {source.source_key}
      </p>
      <p>
        <b>Population</b> {source.population || "Unknown"}
      </p>
      <p>
        <b>Limits</b> {source.limitations || "Unknown"}
      </p>
      <p>
        <b>Licence</b> {source.licence} · {source.flag}
      </p>
      <p>
        <b>Permitted uses</b> {source.permitted_uses.join(", ") || "None specified"}
      </p>
      <p>
        {source.decision ?? "No decision shown"} {source.decision_reference} {source.decided_on}
      </p>
      <details>
        <summary>Source record</summary>
        {source.source_version_id} · Rights revision {source.rights_revision}
        <p>{source.notes}</p>
        {/^https:\/\//i.test(source.url) && (
          <a href={source.url} rel="noopener noreferrer" target="_blank">
            Open source in new tab
          </a>
        )}
      </details>
    </div>
  );
}

function Comparison({ card, api }: { card: Detail; api: Api }) {
  const [older, setOlder] = useState<Detail>();
  const [status, setStatus] = useState("");
  const versions = card.versions
    .filter((v) => v.version < card.summary.version)
    .sort((a, b) => b.version - a.version);
  const [id, setId] = useState(versions[0]?.version_id);
  if (!id) return <p>No earlier numbered version listed.</p>;
  async function compare(key: string) {
    setOlder(undefined);
    setStatus("Loading…");
    try {
      const data = await api.detail(key);
      if (data.summary.card_id !== card.summary.card_id) throw Error();
      setOlder(data);
      setStatus("");
    } catch {
      setStatus("Comparison unavailable. Try again.");
    }
  }
  return (
    <section>
      <h2>What changed</h2>
      <div className="tools">
        <SelectField
          label="Compare with"
          value={id}
          disabled={status === "Loading…"}
          onChange={(e) => {
            setId(e.target.value);
            setOlder(undefined);
          }}
        >
          {versions.map((v) => (
            <option key={v.version_id} value={v.version_id}>
              Version {v.version} · {states[v.state]}
            </option>
          ))}
        </SelectField>
        <Button kind="other" disabled={status === "Loading…"} onClick={() => void compare(id)}>
          Compare versions
        </Button>
      </div>
      <p role="status">{status}</p>
      {older && <Changes older={older} card={card} />}
    </section>
  );
}
function Values({ value }: { value: unknown }) {
  if (Array.isArray(value))
    return value.length === 0 ? (
      <span>None</span>
    ) : (
      <ol>
        {value.map((item: unknown, i) => (
          <li key={i}>
            <Values value={item} />
          </li>
        ))}
      </ol>
    );
  if (value && typeof value === "object")
    return (
      <dl>
        {Object.entries(value as Record<string, unknown>).map(([key, v]) => (
          <div key={key}>
            <dt>{words(key)}</dt>
            <dd>
              <Values value={v} />
            </dd>
          </div>
        ))}
      </dl>
    );
  return (
    <span>{typeof value === "string" ? value : value === undefined ? "Absent" : JSON.stringify(value)}</span>
  );
}
export function Reading({ card, api }: { card: Detail; api: Api }) {
  const f = card.fields;
  const [variant, setVariant] = useState("general");
  const rule = f.variants.find((v) => v.variant === variant);
  return (
    <>
      <nav className="tools" aria-label="Sections">
        {["Example", "Conditions", "Evidence", "History", "Decision"].map((name) => (
          <a key={name} href={"#" + name}>
            {name}
          </a>
        ))}
      </nav>

      <section>
        <h2 id="Example">Parent example</h2>
        <p className="hint">
          Exact statements for one variant. The final reply and its order depend on the situation.
        </p>
        {f.variants.length > 1 && (
          <SelectField
            label="Variant"
            value={variant}
            onChange={(e) => {
              setVariant(e.target.value);
            }}
          >
            {f.variants.map((v) => (
              <option key={v.variant} value={v.variant}>
                {words(v.variant)}
              </option>
            ))}
          </SelectField>
        )}
        <p>{conditions(card, rule?.conditions)}</p>
        <div className="paper">
          <Flags row={card.summary} />
          {f.claims
            .filter((c) => c.variant === variant)
            .map((c) => (
              <p key={c.number}>
                {c.wording} <a href={"#claim" + String(c.number)}>Statement {c.number}</a>
              </p>
            ))}
          {f.disclosure && <p>{f.disclosure}</p>}
        </div>
      </section>
      <section>
        <Comparison card={card} api={api} />
        <h2 id="Conditions">When it applies</h2>
        <p>
          {f.age_min_months}–{f.age_max_months} months · Class {f.content_class}
        </p>
        <p>
          {card.situation?.description} {card.situation?.risk}
        </p>
        {card.situation?.evidence.map((e, i) => (
          <Evidence key={i} card={card} link={e} />
        ))}
        {!f.conditions.length && <p>No conditions recorded.</p>}
        {["safety_critical", "applicability", "personalisation"].map((kind) =>
          f.conditions
            .filter((c) => c.kind === kind)
            .map((c) => {
              const q = card.questions.find((q) => q.summary.version_id === c.question_version_id);
              const fact = q?.fields.fact;
              const match = answerRule(card, c);
              return (
                <article key={c.number}>
                  <h3>
                    {c.number} · {words(kind)}
                  </h3>
                  <p>{c.exclusion ? "Does not apply when" : "Applies when"} · {c.plain_words}</p>
                  {c.caution_claim && <p>See caution in statement {c.caution_claim}</p>}
                  {q && q.summary.state !== "approved" && (
                    <p className="warn">This linked question is not approved. It needs separate review.</p>
                  )}
                  <details>
                    <summary>Condition and answer codes</summary>
                    <Values value={{ condition: c, fact, options: q?.fields.options }} />
                  </details>
                  {q && fact && fact.fact_version_id === c.fact_version_id ? (
                    <>
                      <p>
                        {fact.definition}
                      </p>
                      <p>
                        Question {q.summary.key} · Version {q.summary.version} · {states[q.summary.state]}
                      </p>
                      <p>{q.fields.wording}</p>
                      <p><strong>{match.rule}{match.labels.length > 0 && " · " + match.labels.join(" or ")}</strong></p>
                      <ul>
                        {q.fields.options?.map((o) => (
                          <li key={o.code}>
                            {o.label}
                          </li>
                        ))}
                      </ul>
                    </>
                  ) : (
                    <p className="warn">Question link unavailable</p>
                  )}
                </article>
              );
            }),
        )}
        <h3>Permitted adaptations</h3>
        <p>{f.adaptations.join(" · ") || "None listed"}</p>
        <h3>Variants</h3>
        {f.variants.map((v) => (
          <p key={v.variant}>
            {words(v.variant)} · {conditions(card, v.conditions)}
          </p>
        ))}
        <details>
          <summary>Tags, examples and other details</summary>
          <Values
            value={{
              events: f.events,
              facets: f.facets,
              contexts: f.contexts,
              exclusions: f.exclusions,
              red_flags: f.red_flags,

              examples: f.examples,
              techniques: f.techniques,
              programme: f.programme,
              licence: f.licence,
              incompatible_cards: f.incompatible_cards,
              goal_template_version: f.goal_template_version_id,
              notes: f.notes,
            }}
          />
        </details>
      </section>
      <section>
        <h2 id="Evidence">Statements and evidence</h2>
        {f.claims.map((c) => (
          <article id={"claim" + String(c.number)} key={c.number} className="pair">
            <div>
              <h3>
                Statement {c.number} · {c.kind}
              </h3>
              <p className="tag">
                {words(c.variant)} · {c.locked ? "Exact words" : "See permitted adaptations"}
              </p>
              <p>{c.wording}</p>
              <p>{c.notes}</p>
              <a href="#Example">Back to example</a>
            </div>
            {c.uses_disclosure && f.content_class === 3 && f.disclosure ? (
              <div>
                <b>Disclosure in place of evidence</b>
                <p>{f.disclosure}</p>
              </div>
            ) : (
              <Evidence card={card} link={c.evidence} />
            )}
          </article>
        ))}
      </section>
      <section>
        <h2 id="History">Decision history</h2>
        {card.prior_review?.length ? (
          <>
            <h3>Preparation only · No approval</h3>
            {card.prior_review.map((p, i) => (
              <p key={i}>{p}</p>
            ))}
          </>
        ) : null}
        {!card.history.length && <p>No decisions listed.</p>}
        {card.history.map((h) => (
          <article key={h.event_id}>
            <b>{historyLabel(h.action)}</b>
            <p>
              {states[h.before]} → {states[h.after]} · {time(h.at)} · {h.actor === "staff" ? "Staff member" : "System"}
            </p>
            <p>{h.reason}</p>
            {h.classification && (
              <p>
                {classes[h.classification]} {h.replacement_id && "· Replacement linked"}
              </p>
            )}
            <details>
              <summary>Revision {h.revision}</summary>
              {h.action} · {h.at} · {h.staff_id} · {h.hash} {h.replacement_id}
            </details>
          </article>
        ))}
        <details>
          <summary>Current record</summary>
          <p>
            {card.summary.version_id} · Revision {card.summary.revision} · {card.summary.hash}
          </p>
          <p>Contributors {card.contributors.join(", ") || "None listed"}</p>
        </details>
      </section>
    </>
  );
}
