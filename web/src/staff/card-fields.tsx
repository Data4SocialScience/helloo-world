import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { restore, retain } from "./unsent";
import { Button, SelectField, TextField, Tick } from "../ui/controls";
import { issueText, today, type Schema } from "./policy";
import type { Api } from "./api";

type Fields = Schema["CardFields"];
type Claim = Schema["CardClaim"];
type Condition = Schema["Condition"];
type Asset = Schema["ReviewDetail"];
type Summary = Schema["ReviewSummary"];
type Problem = { target: string; message: string };
const Problems = createContext<Problem[]>([]);

const lists = {
  events: "Event",
  facets: "Facet",
  contexts: "Context",
  exclusions: "Exclusion",
  red_flags: "Red flag",
  techniques: "Technique",
  adaptations: "Adaptation",
  examples: "Example",
};
const variants = {
  general: "General",
  less_time: "Less time",
  no_cost: "No cost",
  multiple_caregivers: "Multiple caregivers",
};
const claimKinds = {
  action: "Action",
  wording: "Wording",
  explanation: "Explanation",
  caution: "Caution",
  exclusion: "Exclusion",
  uncertainty: "Uncertainty",
};
const conditionKinds = {
  safety_critical: "Safety critical",
  applicability: "Applicability",
  personalisation: "Personalisation",
};
const operators = { eq: "Equals", gte: "At least", lte: "At most", in: "One of", exists: "Is known" };
const uuid = (id: string) => /^[a-f\d]{8}-(?:[a-f\d]{4}-){3}[a-f\d]{12}$/i.test(id);
const positive = (n: number) => Number.isSafeInteger(n) && n > 0;
const generalCaution = (c: Claim) =>
  c.locked && c.variant === "general" && (c.kind === "caution" || c.kind === "exclusion");
const approved = (s: Summary) =>
  s.state === "approved" && !!s.review_date && s.review_date > today() && !s.placeholder && !s.synthetic;
const row = (group: string, i: number) => group + "-" + String(i);

// Draft saves replace the whole snapshot. Never send a partial row or coerce
// an intermediate operand (including false, which is a real answer).
function inspect(f: Fields, submitting: boolean): Problem[] {
  const result: Problem[] = [];
  function add(target: string, message: string) {
    result.push({ target, message });
  }
  if (!f.title.trim()) add("title", "Enter a working title.");
  if (!positive(f.content_class) || f.content_class > 5) add("content_class", "Choose a class from 1 to 5.");
  for (const key of ["age_min_months", "age_max_months"] as const) {
    if (!positive(f[key]) || f[key] < 60 || f[key] > 191)
      add(key, (key === "age_min_months" ? "Minimum" : "Maximum") + " age must be 60 to 191 whole months.");
  }
  if (f.age_min_months > f.age_max_months) add("age_max_months", "Maximum age must cover the minimum age.");
  if (f.situation_version_id !== undefined && !uuid(f.situation_version_id))
    add("situation_version_id", "Select a situation.");
  if (f.goal_template_version_id !== undefined && !uuid(f.goal_template_version_id))
    add("goal_template_version_id", "Select a goal template.");
  for (const key of Object.keys(lists) as (keyof typeof lists)[]) {
    f[key].forEach((v, i) => {
      if (!v.trim()) add(row(key, i), lists[key] + " " + String(i + 1) + " needs text.");
    });
  }
  f.incompatible_cards.forEach((id, i) => {
    if (!uuid(id)) add(row("incompatible_cards", i), "Select incompatible card " + String(i + 1) + ".");
  });
  f.claims.forEach((c, i) => {
    const warn = (message: string) => {
      add(row("claims", i), "Statement " + String(c.number) + " · " + message);
    };
    if (!positive(c.number) || c.number <= (f.claims[i - 1]?.number ?? 0))
      warn("Use distinct ascending statement numbers.");
    if (!c.wording.trim()) warn("Enter the exact wording.");
    if (c.evidence) {
      if (!uuid(c.evidence.source_version_id)) warn("Select the supporting source.");
      if (!c.evidence.passage.trim()) warn("Include the supporting passage.");
      if (!c.evidence.location.trim()) warn("Include the location in the source.");
    }
    if (!submitting) return;
    if (["action", "caution", "exclusion"].includes(c.kind) && !c.locked)
      warn("Lock the " + c.kind + " wording.");
    if (!!c.evidence === c.uses_disclosure || (c.uses_disclosure && f.content_class !== 3))
      warn("Use one source or, for class 3 only, the disclosure.");
    if (!f.variants.some((v) => v.variant === c.variant))
      warn("Add a selector for " + variants[c.variant] + ".");
  });
  f.conditions.forEach((c, i) => {
    const warn = (message: string) => {
      add(row("conditions", i), "Condition " + String(c.number) + " · " + message);
    };
    if (!positive(c.number) || f.conditions.findIndex((x) => x.number === c.number) !== i)
      warn("Use a distinct condition number.");
    if (!uuid(c.fact_version_id)) warn("Choose a registered fact.");
    if (!uuid(c.question_version_id)) warn("Choose a question for this fact.");
    if (
      f.conditions.some(
        (x) => x.fact_version_id === c.fact_version_id && x.question_version_id !== c.question_version_id,
      )
    )
      warn("Use the same question for this fact throughout the card.");
    if (!c.plain_words.trim()) warn("Describe the condition in plain words.");
    if (
      (c.exclusion || c.caution_claim !== undefined) &&
      !f.claims.some((x) => x.number === c.caution_claim && generalCaution(x))
    )
      warn("Link a locked general caution or exclusion.");
    const value = c.value;
    if (
      c.operator === "exists"
        ? value !== null
        : c.operator === "in"
          ? !Array.isArray(value) || new Set(value).size < 2 || value.some((v) => !v.trim())
          : c.operator === "eq"
            ? !(
                typeof value === "boolean" ||
                Number.isFinite(value) ||
                (typeof value === "string" && value.trim())
              )
            : !(["gte", "lte"].includes(c.operator) && Number.isFinite(value))
    )
      warn("Choose a matching answer of the right type.");
  });
  f.variants.forEach((v, i) => {
    const warn = (message: string) => {
      add(row("variants", i), variants[v.variant] + " · " + message);
    };
    for (const n of v.conditions) {
      if (!positive(n) || !f.conditions.some((c) => c.number === n))
        warn("Replace or remove missing condition " + String(n) + ".");
    }
    if (submitting && v.variant !== "general" && !v.conditions.length) warn("Choose a condition.");
    if (submitting && v.variant === "general" && v.conditions.length)
      warn("Remove conditions from the general version.");
  });
  if (submitting) {
    if (!f.licence?.trim()) add("licence", "Enter the licence.");
    if (f.content_class === 3 && !f.disclosure?.trim())
      add("disclosure", "Class 3 needs an extrapolation disclosure.");
    if (!f.examples.length) add("examples", "Add an example of parent wording.");
    if (!f.variants.some((v) => v.variant === "general" && v.conditions.length === 0))
      add("variants", "Add an unconditional general version.");
    if (!f.claims.some((c) => c.kind === "action" && c.variant === "general" && c.locked))
      add("claims", "Include a locked general action.");
  }
  return result;
}

export function structuralErrors(fields: Fields) {
  return inspect(fields, false).map((p) => p.message);
}
export function checklist(fields: Fields) {
  return inspect(fields, true).map((p) => p.message);
}

function bindings(f: Fields, questions: Asset[], goals?: Summary[]): Problem[] {
  const result: Problem[] = [];
  f.conditions.forEach((c, i) => {
    const warn = (text: string) => {
      result.push({ target: row("conditions", i), message: "Condition " + String(c.number) + " · " + text });
    };
    const q = questions.find(
      (x) => x.summary.version_id === c.question_version_id && x.summary.kind === "question",
    );
    if (!q?.fields.fact || q.fields.fact.fact_version_id !== c.fact_version_id) {
      warn("Check that the question uses this exact fact version.");
      return;
    }
    if (c.kind === "safety_critical" && !approved(q.summary))
      warn("Choose a currently approved safety question.");
    const type = q.fields.fact.value_type;
    const options = q.fields.options ?? [];
    const matches = (value: string | boolean | number) => options.some((o) => o.value === value);
    const v = c.value;
    const valid =
      c.operator === "exists"
        ? v === null
        : type === "list"
          ? c.operator === "in" && Array.isArray(v) && v.length >= 2 && v.every(matches)
          : type === "number"
            ? ["gte", "lte", "eq"].includes(c.operator) && Number.isFinite(v)
            : c.operator === "eq" &&
              (type === "boolean" ? typeof v === "boolean" : typeof v === "string") &&
              (typeof v === "boolean" || typeof v === "string") &&
              matches(v);
    if (!valid) warn("Match the operator and answer to the " + type + " fact.");
  });
  if (
    f.goal_template_version_id &&
    goals &&
    !goals.some(
      (s) => s.version_id === f.goal_template_version_id && s.kind === "goal_template" && approved(s),
    )
  )
    result.push({
      target: "goal_template_version_id",
      message: "Choose a currently approved goal template.",
    });
  return result;
}
export function dependencyChecks(fields: Fields, questions: Asset[], goals?: Summary[]) {
  return bindings(fields, questions, goals).map((p) => p.message);
}

// Keep choices tied to exact versions. A failed read must not clear existing
// selections or pretend that an empty first page was the full catalogue.
function usePage<T>(
  read: (path: string) => Promise<{ items: T[]; next_cursor: string | null }>,
  path: string,
  label: string,
): { items: T[]; more: ReactNode } {
  const [request, setRequest] = useState({ url: path });
  const [page, setPage] = useState<{
    items: T[];
    cursor: string | null;
    state: "loading" | "failed" | "ready";
  }>({
    items: [],
    cursor: null,
    state: "loading",
  });
  useEffect(() => {
    let active = true;
    void read(request.url)
      .then((data) => {
        if (!Array.isArray(data.items)) throw Error();
        if (active)
          setPage((old) => ({
            state: "ready",
            items: request.url === path ? data.items : [...old.items, ...data.items],
            cursor: data.next_cursor,
          }));
      })
      .catch(() => {
        if (active) setPage((old) => ({ ...old, state: "failed" }));
      });
    return () => {
      active = false;
    };
  }, [read, path, request]);
  function load(url: string) {
    setPage({ ...page, state: "loading" });
    setRequest({ url });
  }
  const more =
    page.state === "loading" ? (
      <span>Loading {label}…</span>
    ) : page.state === "failed" ? (
      <Button
        kind="other"
        onClick={() => {
          load(request.url);
        }}
      >
        Try loading {label} again
      </Button>
    ) : page.cursor ? (
      <Button
        kind="other"
        onClick={() => {
          load(path + (path.includes("?") ? "&" : "?") + "cursor=" + encodeURIComponent(page.cursor ?? ""));
        }}
      >
        More {label}
      </Button>
    ) : null;
  return { items: page.items, more };
}

function useAssets(read: Api["read"], ids: string[]) {
  const key = [...new Set(ids.filter(uuid))].sort().join(",");
  const [cache, setCache] = useState<Record<string, Asset | null>>({});
  const [attempt, retry] = useState(0);
  useEffect(() => {
    let active = true;
    for (const id of key.split(",").filter(Boolean)) {
      void read<Asset>("assets/" + id)
        .then((data) => {
          if (data.summary.version_id !== id || typeof data.fields !== "object") throw Error();
          if (active) setCache((old) => ({ ...old, [id]: data }));
        })
        .catch(() => {
          if (active) setCache((old) => ({ ...old, [id]: null }));
        });
    }
    return () => {
      active = false;
    };
  }, [key, read, attempt]);
  return {
    details: Object.values(cache).filter((x): x is Asset => x !== null),
    retry: ids.some((id) => cache[id] === null) && (
      <Button
        kind="other"
        onClick={() => {
          retry(attempt + 1);
        }}
      >
        Retry unavailable question or template
      </Button>
    ),
  };
}

type Choice = { value: string; label: string };
function Pick({
  label,
  value,
  choices,
  set,
  empty = "Choose…",
}: {
  label: string;
  value: string;
  choices: Choice[];
  set: (value: string) => void;
  empty?: string;
}) {
  return (
    <SelectField
      label={label}
      value={value}
      onChange={(event) => {
        set(event.target.value);
      }}
    >
      <option value="">{empty}</option>
      {value && !choices.some((c) => c.value === value) && (
        <option value={value}>Current selection · {value} · check availability</option>
      )}
      {choices.map((c) => (
        <option key={c.value} value={c.value}>
          {c.label}
        </option>
      ))}
    </SelectField>
  );
}
function Fixed<T extends string>({
  label,
  value,
  labels,
  set,
}: {
  label: string;
  value: T;
  labels: Record<T, string>;
  set: (value: T) => void;
}) {
  return (
    <SelectField
      label={label}
      value={value}
      onChange={(event) => {
        set(event.target.value as T);
      }}
    >
      {(Object.keys(labels) as T[]).map((k) => (
        <option key={k} value={k}>
          {labels[k]}
        </option>
      ))}
    </SelectField>
  );
}

function Words({ label, value, set }: { label: string; value?: string; set: (text: string) => void }) {
  return (
    <div className="field">
      <label>
        {label}
        <textarea
          rows={2}
          dir="auto"
          value={value ?? ""}
          onChange={(e) => {
            set(e.target.value);
          }}
        />
      </label>
    </div>
  );
}

// Use a text control so the browser cannot discard an incomplete decimal.
// NaN cannot be saved. Keep the exact characters until the number is complete.
type PartialNumbers = Map<string, string>;
const partialKey = "editing-numbers";
function Numeric({
  label,
  value,
  set,
  whole,
  name = label,
}: {
  label: string;
  value: number;
  set: (n: number) => void;
  whole?: boolean;
  name?: string;
}) {
  const [raw, setRaw] = useState(() =>
    Number.isNaN(value) ? (restore<PartialNumbers>(partialKey)?.get(name) ?? "") : "",
  );
  return (
    <TextField
      label={label}
      inputMode={whole ? "numeric" : "decimal"}
      value={Number.isNaN(value) || (raw !== "" && Number(raw) === value) ? raw : String(value)}
      onChange={(e) => {
        const text = e.target.value;
        setRaw(text);
        const n = Number(text);
        const valid = (whole ? /^\d+$/ : /^-?\d+(?:\.\d+)?$/).test(text);
        const partial = new Map(restore<PartialNumbers>(partialKey));
        const complete = valid && Number.isFinite(n);
        if (complete) partial.delete(name);
        else partial.set(name, text);
        retain(partialKey, partial.size ? partial : undefined);
        set(complete ? n : NaN);
      }}
    />
  );
}

function Repeat<T>({
  name,
  label,
  values,
  set,
  create,
  children,
}: {
  name: string;
  label: string;
  values: T[];
  set: (next: T[]) => void;
  create: () => T;
  children: (item: T, change: (item: T) => void, index: number) => ReactNode;
}) {
  // Local identifiers never enter the wire data. In particular, deleting a
  // row must not shift focus or incomplete number input into another row.
  const problems = useContext(Problems);
  const [keys, setKeys] = useState(() => values.map((_, i) => i));
  const [next, setNext] = useState(values.length);
  const ids = values.map((_, i) => keys[i] ?? next + i);
  return (
    <div id={"edit-" + name} tabIndex={-1}>
      {values.map((item, i) => (
        <article key={ids[i]} id={"edit-" + row(name, i)} tabIndex={-1}>
          {problems
            .filter((p) => p.target === row(name, i))
            .map((p, j) => (
              <p className="field-error" key={j}>
                {p.message}
              </p>
            ))}
          {children(
            item,
            (replacement) => {
              set(values.map((old, j) => (i === j ? replacement : old)));
            },
            i,
          )}
          <Button
            kind="quiet"
            onClick={() => {
              setKeys(ids.filter((_, j) => j !== i));
              set(values.filter((_, j) => j !== i));
            }}
          >
            Remove {label} {i + 1}
          </Button>
        </article>
      ))}
      <Button
        kind="other"
        onClick={() => {
          const key = Math.max(next, ...ids) + 1;
          setKeys([...ids, key]);
          setNext(key + 1);
          set([...values, create()]);
        }}
      >
        Add {label}
      </Button>
    </div>
  );
}

function Operand({
  condition: c,
  question,
  set,
}: {
  condition: Condition;
  question?: Asset;
  set: (v: Condition["value"]) => void;
}) {
  const v = c.value;
  if (c.operator === "exists")
    return v === null ? (
      <p>No answer is required.</p>
    ) : (
      <Button
        kind="other"
        onClick={() => {
          set(null);
        }}
      >
        Clear previous answer for “Is known”
      </Button>
    );
  const options = question?.fields.options ?? [];
  if (c.operator === "in") {
    const codes = Array.isArray(v) ? v : [];
    const choices = options.flatMap((o) =>
      typeof o.value === "string" ? [{ value: o.value, label: o.label }] : [],
    );
    return (
      <>
        <p>Choose at least two different matching answers.</p>
        <Repeat
          name={"answers-" + String(c.number)}
          values={codes}
          label="matching answer"
          create={() => ""}
          set={set}
        >
          {(answer, edit, i) => (
            <Pick label={"Matching answer " + String(i + 1)} value={answer} choices={choices} set={edit} />
          )}
        </Repeat>
      </>
    );
  }
  if (c.operator === "gte" || c.operator === "lte" || question?.fields.fact?.value_type === "number")
    return (
      <Numeric
        label="Matching number"
        name={"answer-" + String(c.number)}
        value={typeof v === "number" ? v : NaN}
        set={set}
      />
    );
  const index = options.findIndex((o) => o.value === v);
  return (
    <Pick
      label="Matching answer"
      value={index < 0 ? "" : String(index)}
      choices={options.map((o, i) => ({ value: String(i), label: o.label + " · " + String(o.value) }))}
      set={(key) => {
        set(key ? (options[Number(key)]?.value ?? null) : null);
      }}
    />
  );
}

function Statement({
  claim: c,
  set,
  sources,
}: {
  claim: Claim;
  set: (next: Claim) => void;
  sources: Schema["SourceView"][];
}) {
  function patch(values: Partial<Claim>) {
    set({ ...c, ...values });
  }
  const evidence = c.evidence;
  const source = sources.find((s) => s.source_version_id === evidence?.source_version_id);
  return (
    <>
      <h3>Statement {c.number}</h3>
      <div className="pair">
        <Fixed
          label="Statement kind"
          value={c.kind}
          labels={claimKinds}
          set={(kind) => {
            patch({ kind });
          }}
        />
        <Fixed
          label="Wording variant"
          value={c.variant}
          labels={variants}
          set={(variant) => {
            patch({ variant });
          }}
        />
      </div>
      <Words
        label="Exact wording"
        value={c.wording}
        set={(wording) => {
          patch({ wording });
        }}
      />
      <Tick
        label="Lock this wording word for word"
        checked={c.locked}
        onChange={(locked) => {
          patch({ locked });
        }}
      />
      <Tick
        label="Use the class 3 disclosure"
        checked={c.uses_disclosure}
        onChange={(uses_disclosure) => {
          patch({ uses_disclosure });
        }}
      />
      {evidence ? (
        <>
          <Pick
            label="Supporting source"
            value={evidence.source_version_id}
            choices={sources.map((s) => ({
              value: s.source_version_id,
              label: s.citation + " · " + s.source_version_id,
            }))}
            set={(id) => {
              patch({ evidence: { ...evidence, source_version_id: id } });
            }}
          />
          {source && (
            <aside className="source">
              <p>Population · {source.population}</p>
              <p>Limitations · {source.limitations}</p>
              <p>
                Licence · {source.licence} · Rights {source.current.state}
              </p>
              <p>Allowed uses · {source.current.permitted_uses.join(", ") || "None listed"}</p>
            </aside>
          )}
          <Words
            label="Supporting passage"
            value={evidence.passage}
            set={(passage) => {
              patch({ evidence: { ...evidence, passage } });
            }}
          />
          <TextField
            label="Location in source"
            value={evidence.location}
            onChange={(e) => {
              patch({ evidence: { ...evidence, location: e.target.value } });
            }}
          />
          <Button
            kind="quiet"
            onClick={() => {
              patch({ evidence: undefined });
            }}
          >
            Remove evidence
          </Button>
        </>
      ) : (
        <Button
          kind="other"
          onClick={() => {
            patch({ evidence: { source_version_id: "", passage: "", location: "" } });
          }}
        >
          Add evidence
        </Button>
      )}
      <Words
        label="Statement notes"
        value={c.notes}
        set={(notes) => {
          patch({ notes });
        }}
      />
    </>
  );
}

function describe(s: Summary) {
  return s.key + " · Version " + String(s.version) + " · " + s.state;
}

function Rule({
  condition: c,
  set,
  facts,
  questions,
  details,
  claims,
}: {
  condition: Condition;
  set: (next: Condition) => void;
  facts: Schema["FactDefinition"][];
  questions: Summary[];
  details: Asset[];
  claims: Claim[];
}) {
  function patch(values: Partial<Condition>) {
    set({ ...c, ...values });
  }
  const q = details.find(
    (a) => a.summary.version_id === c.question_version_id && a.summary.kind === "question",
  );
  const fact = q?.fields.fact;
  return (
    <>
      <h3>Condition {c.number}</h3>
      <Fixed
        label="Condition kind"
        value={c.kind}
        labels={conditionKinds}
        set={(kind) => {
          patch({ kind });
        }}
      />
      <Pick
        label="Registered fact"
        value={c.fact_version_id}
        choices={facts.map((f) => ({
          value: f.fact_version_id,
          label: f.key + " · " + f.definition + " · " + f.value_type + " · " + f.fact_version_id,
        }))}
        set={(fact_version_id) => {
          patch({ fact_version_id });
        }}
      />
      <Pick
        label="Question version"
        value={c.question_version_id}
        choices={questions.map((s) => ({ value: s.version_id, label: describe(s) }))}
        set={(question_version_id) => {
          patch({ question_version_id });
        }}
      />
      {q && (
        <aside className="source">
          <p>{q.fields.wording}</p>
          <p>
            {approved(q.summary) ? "Approved" : "Unavailable for use"} · {fact?.definition} ·{" "}
            {fact?.value_type}
          </p>
          {fact && c.fact_version_id !== fact.fact_version_id && (
            <Button
              kind="other"
              onClick={() => {
                patch({ fact_version_id: fact.fact_version_id });
              }}
            >
              Use this question’s fact · {fact.key} · {fact.fact_version_id}
            </Button>
          )}
        </aside>
      )}
      <Fixed
        label="Operator"
        value={c.operator}
        labels={operators}
        set={(operator) => {
          patch({ operator });
        }}
      />
      <p>Current matching answer · {JSON.stringify(c.value)}</p>
      <Operand
        condition={c}
        question={q}
        set={(value) => {
          patch({ value });
        }}
      />
      <Words
        label="Condition in plain words"
        value={c.plain_words}
        set={(plain_words) => {
          patch({ plain_words });
        }}
      />
      <Tick
        label="Matching answer excludes this card"
        checked={c.exclusion}
        onChange={(exclusion) => {
          patch({ exclusion });
        }}
      />
      <Pick
        label="Linked general caution or exclusion"
        value={String(c.caution_claim ?? "")}
        choices={claims
          .filter(generalCaution)
          .map((x) => ({ value: String(x.number), label: String(x.number) + " · " + x.wording }))}
        set={(value) => {
          patch({ caution_claim: value ? Number(value) : undefined });
        }}
      />
      <Words
        label="Condition notes"
        value={c.notes}
        set={(notes) => {
          patch({ notes });
        }}
      />
    </>
  );
}

function Preview({ fields }: { fields: Fields }) {
  return (
    <details id="edit-preview">
      <summary>Preview draft wording · includes unsaved changes</summary>
      <p>Each version shows only the words entered for it. No advice is generated.</p>
      {fields.variants.map((v, i) => (
        <article key={i}>
          <h3>{variants[v.variant]}</h3>
          <p>Conditions · {v.conditions.join(", ") || "None"}</p>
          {fields.claims
            .filter((c) => c.variant === v.variant)
            .map((c) => (
              <p key={c.number} dir="auto">
                {c.locked && <strong>Locked · </strong>}
                {c.wording}
              </p>
            ))}
        </article>
      ))}
    </details>
  );
}

function issueTarget(issue: Schema["StaffIssue"], f: Fields) {
  const [, key, index] = /^\/(?:fields\/)?([a-z_]+)(?:\/(\d+))?/.exec(issue.pointer) ?? [];
  if (
    !key ||
    (!Object.hasOwn(f, key) &&
      ![
        "situation_version_id",
        "goal_template_version_id",
        "notes",
        "licence",
        "programme",
        "disclosure",
      ].includes(key))
  )
    return "title";
  const value = f[key as keyof Fields];
  return Array.isArray(value) && index && Number(index) < value.length ? row(key, Number(index)) : key;
}

export function CardFieldsEditor({
  fields: f,
  change,
  api,
  issues,
}: {
  fields: Fields;
  change: (fields: Fields) => void;
  api: Api;
  issues: Schema["StaffIssue"][];
}) {
  const sources = usePage<Schema["SourceView"]>(api.read, "catalog?kind=source", "sources");
  const situations = usePage<Schema["SituationView"]>(api.read, "catalog?kind=situation", "situations");
  const facts = usePage<Schema["FactDefinition"]>(api.read, "catalog?kind=fact", "facts");
  const questions = usePage<Summary>(api.read, "assets?kind=question", "questions");
  const goals = usePage<Summary>(api.read, "assets?kind=goal_template", "goal templates");
  const cards = usePage<Schema["CardSummary"]>(api.read, "cards", "cards");
  const assets = useAssets(api.read, [
    ...f.conditions.map((c) => c.question_version_id),
    f.goal_template_version_id ?? "",
  ]);
  const goal = assets.details.find(
    (d) => d.summary.version_id === f.goal_template_version_id && d.summary.kind === "goal_template",
  );
  const problems = [
    ...inspect(f, true),
    ...bindings(f, assets.details, goal ? [goal.summary] : []),
    ...issues.map((i) => ({ target: issueTarget(i, f), message: issueText(i) })),
  ];
  function patch(values: Partial<Fields>) {
    change({ ...f, ...values });
  }
  function field(target: string, input: ReactNode) {
    return (
      <div key={target} id={"edit-" + target} tabIndex={-1}>
        {input}
        {problems
          .filter((p) => p.target === target)
          .map((p, i) => (
            <p className="field-error" key={i}>
              {p.message}
            </p>
          ))}
      </div>
    );
  }
  function strings(key: keyof typeof lists) {
    const label = lists[key];
    return (
      <Repeat
        key={key}
        name={key}
        label={label.toLowerCase()}
        values={f[key]}
        create={() => ""}
        set={(values) => {
          patch({ [key]: values });
        }}
      >
        {(value, set, i) => <Words label={label + " " + String(i + 1)} value={value} set={set} />}
      </Repeat>
    );
  }
  const situation = situations.items.find((s) => s.version_id === f.situation_version_id);
  return (
    <Problems.Provider value={problems}>
      <section className="paper">
        <h2>Before submitting</h2>
        {problems.length ? (
          <ul>
            {problems.map((p, i) => (
              <li key={i}>
                <a
                  href={"#edit-" + p.target}
                  onClick={(event) => {
                    event.preventDefault();
                    const target = document.getElementById("edit-" + p.target);
                    (
                      target?.querySelector<HTMLElement>("input, textarea, select, button") ?? target
                    )?.focus();
                  }}
                >
                  {p.message}
                </a>
              </li>
            ))}
          </ul>
        ) : (
          <p>The server will recheck the draft and all linked versions.</p>
        )}
        <div className="tools">
          {sources.more}
          {situations.more}
          {facts.more}
          {questions.more}
          {goals.more}
          {cards.more}
          {assets.retry}
        </div>
        <Preview fields={f} />
      </section>
      <section className="paper">
        <h2>Card details</h2>
        {field(
          "title",
          <TextField
            label="Working title"
            dir="auto"
            value={f.title}
            onChange={(e) => {
              patch({ title: e.target.value });
            }}
          />,
        )}
        {field(
          "content_class",
          <SelectField
            label="Content class"
            value={f.content_class}
            onChange={(e) => {
              patch({ content_class: Number(e.target.value) });
            }}
          >
            {[1, 2, 3, 4, 5].map((n) => (
              <option key={n}>{n}</option>
            ))}
          </SelectField>,
        )}
        <div className="pair">
          {field(
            "age_min_months",
            <Numeric
              label="Minimum age in months"
              whole
              value={f.age_min_months}
              set={(age_min_months) => {
                patch({ age_min_months });
              }}
            />,
          )}
          {field(
            "age_max_months",
            <Numeric
              label="Maximum age in months"
              whole
              value={f.age_max_months}
              set={(age_max_months) => {
                patch({ age_max_months });
              }}
            />,
          )}
        </div>
        {field(
          "situation_version_id",
          <Pick
            label="Situation"
            value={f.situation_version_id ?? ""}
            empty="No situation"
            choices={situations.items.map((s) => ({
              value: s.version_id,
              label: s.description + " · " + s.version_id,
            }))}
            set={(id) => {
              patch({ situation_version_id: id || undefined });
            }}
          />,
        )}
        {situation && <p>Risk · {situation.risk}</p>}
        {field(
          "programme",
          <TextField
            label="Programme"
            value={f.programme ?? ""}
            onChange={(e) => {
              patch({ programme: e.target.value });
            }}
          />,
        )}
        {field(
          "licence",
          <TextField
            label="Licence"
            value={f.licence ?? ""}
            onChange={(e) => {
              patch({ licence: e.target.value });
            }}
          />,
        )}
        {field(
          "disclosure",
          <Words
            label="Extrapolation disclosure"
            value={f.disclosure}
            set={(disclosure) => {
              patch({ disclosure });
            }}
          />,
        )}
      </section>
      <section>
        <h2>Statements and evidence</h2>
        <Repeat<Claim>
          name="claims"
          label="statement"
          values={f.claims}
          set={(claims) => {
            patch({ claims });
          }}
          create={() => ({
            number:
              Math.max(
                0,
                ...f.claims.map((c) => c.number),
                ...f.conditions.map((c) => c.caution_claim ?? 0),
              ) + 1,
            kind: "explanation",
            variant: "general",
            wording: "",
            locked: false,
            uses_disclosure: false,
          })}
        >
          {(c, set) => <Statement claim={c} set={set} sources={sources.items} />}
        </Repeat>
      </section>
      <section>
        <h2>Conditions and questions</h2>
        <p>Set each rule explicitly. Notes never change when a card applies.</p>
        <Repeat<Condition>
          name="conditions"
          label="condition"
          values={f.conditions}
          set={(conditions) => {
            patch({ conditions });
          }}
          create={() => ({
            number:
              Math.max(0, ...f.conditions.map((c) => c.number), ...f.variants.flatMap((v) => v.conditions)) +
              1,
            kind: "applicability",
            fact_version_id: "",
            question_version_id: "",
            operator: "eq",
            value: null,
            plain_words: "",
            exclusion: false,
          })}
        >
          {(c, set) => (
            <Rule
              condition={c}
              set={set}
              facts={facts.items}
              questions={questions.items}
              details={assets.details}
              claims={f.claims}
            />
          )}
        </Repeat>
      </section>
      <section>
        <h2>Variant selectors</h2>
        <Repeat<Schema["VariantRule"]>
          name="variants"
          label="variant"
          values={f.variants}
          set={(values) => {
            patch({ variants: values });
          }}
          create={() => ({ variant: "general", conditions: [] })}
        >
          {(v, set, i) => (
            <>
              <Fixed
                label="Variant"
                labels={variants}
                value={v.variant}
                set={(variant) => {
                  set({ ...v, variant });
                }}
              />
              <Repeat
                name={row("selector", i)}
                label="condition reference"
                values={v.conditions}
                create={() => 0}
                set={(conditions) => {
                  set({ ...v, conditions });
                }}
              >
                {(n, edit, j) => (
                  <Pick
                    label={"Condition reference " + String(j + 1)}
                    value={n ? String(n) : ""}
                    set={(value) => {
                      edit(Number(value));
                    }}
                    choices={f.conditions.map((c) => ({
                      value: String(c.number),
                      label: String(c.number) + " · " + c.plain_words,
                    }))}
                  />
                )}
              </Repeat>
            </>
          )}
        </Repeat>
      </section>
      <section>
        <h2>Examples and permitted adaptations</h2>
        <p>Use invented examples. Adaptations apply only to unlocked wording.</p>
        {strings("examples")}
        {strings("adaptations")}
      </section>
      <section>
        <h2>When it applies</h2>
        {strings("events")}
        {strings("facets")}
        {strings("contexts")}
        {strings("exclusions")}
        {strings("red_flags")}
        {strings("techniques")}
        <Repeat
          name="incompatible_cards"
          label="incompatible card"
          values={f.incompatible_cards}
          set={(incompatible_cards) => {
            patch({ incompatible_cards });
          }}
          create={() => ""}
        >
          {(id, set) => (
            <Pick
              label="Incompatible card"
              value={id}
              set={set}
              choices={cards.items.map((s) => ({ value: s.card_id, label: s.title + " · " + s.card_id }))}
            />
          )}
        </Repeat>
        {field(
          "goal_template_version_id",
          <Pick
            label="Goal template"
            value={f.goal_template_version_id ?? ""}
            empty="No goal template"
            choices={goals.items.map((s) => ({ value: s.version_id, label: describe(s) }))}
            set={(id) => {
              patch({ goal_template_version_id: id || undefined });
            }}
          />,
        )}
        {goal && (
          <p>
            {goal.fields.behaviour} · {goal.fields.criteria}
          </p>
        )}
        {field(
          "notes",
          <Words
            label="Author notes"
            value={f.notes}
            set={(notes) => {
              patch({ notes });
            }}
          />,
        )}
      </section>
    </Problems.Provider>
  );
}
