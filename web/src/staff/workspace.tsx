import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Button, SelectField, TextField, Notice } from "../ui/controls";
import { Failure, type Api } from "./api";
import {
  allowed,
  issueText,
  missingLinks,
  openHolds,
  restricted,
  states,
  today,
  type Detail,
  type Staff,
  type Schema,
  type Summary,
} from "./policy";
import { Reading } from "./detail";
import { Decisions } from "./decisions";
import "./workspace.css";

type Props = { staff: Staff; api: Api; signOut: () => void };
function Use({ row }: { row: Summary }) {
  // DECISION_PENDING: D26 no grace period or reaffirmation.
  if (row.held) return <>Held · Check scope</>;
  if (row.state === "published" && row.review_date && row.review_date <= today())
    return <>Expired · Not serving</>;
  return (
    <>
      {row.serving_version ? "In use · Version " + String(row.serving_version) : "No serving version shown"}
    </>
  );
}
function Flags({ row }: { row: Summary }) {
  return (
    <>
      {row.placeholder && <strong className="warn">Placeholder — unreviewed </strong>}
      {row.synthetic && <strong className="warn">Synthetic </strong>}
    </>
  );
}
function Restrictions({ card, staff }: { card: Detail; staff: Staff }) {
  const s = card.summary;
  const holds = openHolds(card);
  const own = card.contributors.includes(staff.staff_id);
  return (
    <>
      <Flags row={s} />
      {holds.length > 0 && (
        <aside className="warn">
          <h2>
            {holds.length} open {holds.length === 1 ? "concern" : "concerns"}
          </h2>
          {holds.map((h) => (
            <p key={h.hold_id}>
              {h.reason} · {h.origin} ·{" "}
              {h.scope === "all"
                ? "All versions, including future versions"
                : h.versions
                    .map((id) => card.versions.find((v) => v.version_id === id)?.version ?? "Unknown")
                    .join(", ")}{" "}
              · {h.placed_at} · {h.placed_by}
            </p>
          ))}
          <p>Only an independent clinical reviewer can clear a concern.</p>
        </aside>
      )}
      {restricted(card) && <p className="warn">Held. Approval and publication are blocked.</p>}
      {own && (
        <p className="warn">
          You helped write this version. Another reviewer must approve it. You cannot clear its holds.
        </p>
      )}
      {missingLinks(card) && (
        <p className="warn">Evidence or a question is missing. Approval and publication are unavailable.</p>
      )}
      {card.issues.map((issue, i) => (
        <p className="warn" key={i}>
          {issueText(issue)}
        </p>
      ))}
      {s.state === "in_review" &&
        (!staff.roles.includes("clinical_reviewer") || !staff.review_classes.includes(s.content_class)) && (
          <p>A clinical reviewer assigned to this class is needed.</p>
        )}
      {s.state === "approved" && !allowed(card, staff).includes("publish") && (
        <p className="warn">
          {s.serving_version_id || card.versions.some((v) => v.state === "published")
            ? "Replacement publication unavailable. The previous version and proposed class must be verified."
            : "Publication unavailable. Check publisher access, approval and review date."}
        </p>
      )}
      {s.state === "in_review" &&
        !allowed(card, staff).includes("approve") &&
        !own &&
        !restricted(card) &&
        !card.issues.length && <p className="warn">Approval unavailable for this account or version.</p>}
      {card.approved_by && (
        <p>
          Approved by {card.approver_role?.replaceAll("_", " ")} · {card.approved_by} · {card.approved_at}
        </p>
      )}
    </>
  );
}
const fields = [
  ["state", "State", Object.keys(states)],
  ["age_band", "Age band", ["5-8", "9-11", "12-15"]],
  ["content_class", "Class", ["1", "2", "3", "4", "5"]],
  ["placeholder", "Placeholder", ["true", "false"]],
  ["held", "Held", ["true", "false"]],
] as const;
function queryWithoutPage(query: URLSearchParams) {
  return [...query].filter(([key]) => key !== "cursor" && key !== "limit");
}
export default function Workspace({ staff, api, signOut }: Props) {
  const [filters, setFilters] = useState<Record<string, string>>({});
  const [pages, setPages] = useState<string[]>([]);
  const [query, queryFor] = useState(new URLSearchParams("limit=10"));
  const [next, setNext] = useState("");
  const [list, show] = useState<Schema["CardList"]>();
  const [id, open] = useState("");
  const [card, display] = useState<Detail>();
  const [error, fail] = useState("");
  const [locked, lock] = useState(false);
  const [reload, retry] = useState(0);
  const focus = useRef("");
  useEffect(() => {
    let active = true;
    const load = async () => {
      try {
        if (id) {
          const d = await api.detail(id);
          if (active) display(d);
        } else {
          const l = await api.list(query);
          if (active) show(l);
        }
      } catch (e) {
        if (active)
          fail(
            e instanceof Failure && e.status === 404
              ? "Record unavailable."
              : "Could not load this record. Try again.",
          );
      }
    };
    void load();
    return () => {
      active = false;
    };
  }, [api, id, query, reload]);
  const selected = card?.summary.version_id;
  useLayoutEffect(() => {
    if (selected || list) {
      const target = list && focus.current ? document.getElementById(focus.current) : null;
      (target ?? document.querySelector("h1"))?.focus();
    }
  }, [selected, list]);
  function go(key: string) {
    if (locked) return;
    if (key && list) {
      const index = list.items.findIndex((v) => v.version_id === key);
      setNext(list.items[index + 1]?.version_id ?? "");
      focus.current = key;
    }
    if (!key) setNext("");
    display(undefined);
    show(undefined);
    fail("");
    open(key);
  }
  function filter(values: Record<string, string>, stack: string[] = []) {
    const q = new URLSearchParams({ limit: "10" });
    for (const [key, value] of Object.entries(values)) if (value) q.set(key, value);
    const cursor = stack.at(-1);
    if (cursor) q.set("cursor", cursor);
    setFilters(values);
    setPages(stack);
    focus.current = "";
    go("");
    queryFor(q);
  }
  const s = card?.summary;
  return (
    <div className="staff">
      <a href="#main" className="button skip-link">
        Skip to main content
      </a>
      <header>
        <p className="wordmark">
          Parvarish <span> / Staff</span>
        </p>
        <Button kind="quiet" onClick={signOut}>
          Sign out
        </Button>
      </header>
      <main id="main" tabIndex={-1}>
        <p className="hint">{staff.roles.map((r) => r.replaceAll("_", " ")).join(" · ")}</p>
        {id && (
          <Button
            kind="quiet"
            disabled={locked}
            onClick={() => {
              go("");
            }}
          >
            Back to list
          </Button>
        )}
        {error ? (
          <>
            <Notice kind="problem">{error}</Notice>
            <Button
              onClick={() => {
                fail("");
                retry(reload + 1);
              }}
            >
              Retry
            </Button>
          </>
        ) : card && s ? (
          <>
            <h1 tabIndex={-1}>
              {s.title} · Version {s.version}
            </h1>
            <p>
              <b className="tag">
                {states[s.state]} {s.state === "in_review" && "· Frozen"}
              </b>{" "}
              <Use row={s} /> · Review date {s.review_date ?? "not set"}{" "}
              {card.approval_cycle && " · Cycle " + String(card.approval_cycle)}
            </p>
            <Restrictions card={card} staff={staff} />
            <div className="tools">
              {card.versions
                .filter((v) => v.version_id !== id)
                .map((v) => (
                  <Button
                    kind="quiet"
                    disabled={locked}
                    key={v.version_id}
                    onClick={() => {
                      go(v.version_id);
                    }}
                  >
                    Open version {v.version} · {states[v.state]}
                  </Button>
                ))}
            </div>
            <Reading card={card} api={api} key={String(s.revision)} />
            <Decisions card={card} staff={staff} api={api} lock={lock} update={display} />
            <Button
              kind="other"
              disabled={locked}
              onClick={() => {
                go("");
              }}
            >
              Return to library
            </Button>{" "}
            {next && !card.versions.some((v) => v.version_id === next) && (
              <Button
                kind="quiet"
                disabled={locked}
                onClick={() => {
                  setNext("");
                  focus.current = next;
                  go(next);
                }}
              >
                Open next card
              </Button>
            )}
          </>
        ) : list ? (
          <>
            <h1 tabIndex={-1}>Card library</h1>
            <div className="tools">
              <Button
                kind="other"
                onClick={() => {
                  filter({});
                }}
              >
                All cards
              </Button>
              <Button
                kind="other"
                onClick={() => {
                  filter({ state: "in_review" });
                }}
              >
                In review
              </Button>
              <Button
                kind="other"
                onClick={() => {
                  filter({ held: "true" });
                }}
              >
                Held
              </Button>
              <Button
                kind="other"
                onClick={() => {
                  filter({ due_by: today() });
                }}
              >
                Due today or earlier
              </Button>
            </div>
            <details>
              <summary>More filters</summary>
              <form
                className="filters"
                onSubmit={(e) => {
                  e.preventDefault();
                  filter(filters);
                }}
              >
                {fields.map(([key, label, options]) => (
                  <SelectField
                    key={key}
                    label={label}
                    value={filters[key] ?? ""}
                    onChange={(e) => {
                      setFilters({ ...filters, [key]: e.target.value });
                    }}
                  >
                    <option value="">Any</option>
                    {options.map((o) => (
                      <option key={o} value={o}>
                        {o === "true" ? "Yes" : o === "false" ? "No" : o.replaceAll("_", " ")}
                      </option>
                    ))}
                  </SelectField>
                ))}
                <TextField
                  type="date"
                  label="Due by"
                  value={filters.due_by ?? ""}
                  onChange={(e) => {
                    setFilters({ ...filters, due_by: e.target.value });
                  }}
                />
                <Button type="submit">Apply filters</Button>
              </form>
            </details>
            <p className="hint" role="status">
              {list.items.length} shown · Page {pages.length + 1}{" "}
              {Array.from(query)
                .filter(([k]) => k !== "limit" && k !== "cursor")
                .map(([k, v]) => " · " + k.replaceAll("_", " ") + " " + v.replaceAll("_", " "))}
            </p>
            {!list.items.length && <p>{query.size > 1 ? "No matching cards." : "The library is empty."}</p>}
            {list.items.map((row) => (
              <article className="row" key={row.version_id}>
                <div>
                  <Button
                    id={row.version_id}
                    kind="quiet"
                    onClick={() => {
                      go(row.version_id);
                    }}
                  >
                    {row.title}
                  </Button>
                  <Flags row={row} />
                </div>
                <div>
                  <span className="tag">
                    Version {row.version} · {states[row.state]}
                  </span>
                </div>
                <div>
                  <Use row={row} />
                </div>
                <div>
                  Review date
                  <br />
                  {row.review_date ?? "Not set"}
                </div>
              </article>
            ))}
            <div className="tools">
              {pages.length > 0 && (
                <Button
                  kind="other"
                  onClick={() => {
                    filter(Object.fromEntries(queryWithoutPage(query)), pages.slice(0, -1));
                  }}
                >
                  Previous page
                </Button>
              )}
              {list.next_cursor && (
                <Button
                  onClick={() => {
                    filter(Object.fromEntries(queryWithoutPage(query)), [...pages, list.next_cursor ?? ""]);
                  }}
                >
                  More cards
                </Button>
              )}
            </div>
          </>
        ) : (
          <p role="status">Loading…</p>
        )}
      </main>
    </div>
  );
}
