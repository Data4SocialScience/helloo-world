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
import { ApprovalBlock, coverage, Flags, time } from "./presentation";
import { Access } from "./access";
import { SharedList, SharedReading } from "./catalog";
import { Create, creation } from "./create";
import { Editor, recovery } from "./editor";
import { Intake } from "./intake";
import { Rights } from "./rights";
import { Submit } from "./submit";
import { hasDrafts, retain } from "./unsent";
import { loadRecord, type Asset, type RecordDetail } from "./writing";
import "./workspace.css";

type View = "library" | "edit" | "cards" | "assets" | "shared" | "asset" | "access" | "intake";

type Props = { staff: Staff; api: Api; signOut: () => void };
function Use({ row }: { row: Summary }) {
  // DECISION_PENDING: D26 no grace period or reaffirmation.
  if (row.held)
    return (
      <>
        Held ·{" "}
        {row.serving_version ? `In use · Version ${String(row.serving_version)}` : "No serving version shown"}
      </>
    );
  if (row.state === "published" && row.review_date && row.review_date <= today())
    return <>Expired · Not serving</>;
  return (
    <>
      {row.serving_version ? "In use · Version " + String(row.serving_version) : "No serving version shown"}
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
            <div key={h.hold_id}>
              <p>
                {h.reason} ·{" "}
                {h.origin === "import"
                  ? "Imported concern"
                  : h.origin === "clinician"
                    ? "Clinician"
                    : h.origin}{" "}
                · {coverage(card, h)} · {time(h.placed_at)}
              </p>
              <details>
                <summary>Concern details</summary>
                Staff reference {h.placed_by} · {h.placed_at} · {h.versions.join(", ")}
              </details>
            </div>
          ))}
          <p>
            Only an independent clinical reviewer can clear a clinical concern. Rights stops require written
            proof and founder clearance.
          </p>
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
          {issueText(issue, card)}
        </p>
      ))}
      <ApprovalBlock
        card={card}
        clinical={staff.roles.includes("clinical_reviewer")}
        assigned={staff.review_classes.includes(s.content_class)}
      />
      {staff.roles.includes("publisher") &&
        s.state === "approved" &&
        !allowed(card, staff).includes("publish") && (
          <p className="warn">
            {s.serving_version_id || card.versions.some((v) => v.state === "published")
              ? "Replacement publication unavailable. The previous version and proposed class must be verified."
              : "Publication unavailable. Check publisher access, approval and review date."}
          </p>
        )}
      {card.approved_by && (
        <>
          <p>
            Approved by {card.approver_role?.replaceAll("_", " ") ?? "staff"} · {time(card.approved_at)}
          </p>
          <details>
            <summary>Approval details</summary>
            {card.approved_by} · {card.approved_at}
          </details>
        </>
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
  const author = staff.roles.includes("author");
  const publisher = staff.roles.includes("publisher");
  const [view, visit] = useState<View>(() =>
    author ? (creation()?.resource ?? (recovery() ? "edit" : "library")) : "library",
  );
  const [asset, material] = useState<Asset>();
  const [from, copy] = useState<RecordDetail>();
  const [id, open] = useState(() => (author ? (recovery()?.summary.version_id ?? "") : ""));
  const [card, display] = useState<Detail>();
  const [error, fail] = useState("");
  const [locked, lock] = useState(false);
  const [created, confirmCreation] = useState("");
  const [reload, retry] = useState(0);
  const focus = useRef("");
  useEffect(() => {
    let active = true;
    const load = async () => {
      try {
        if (view === "edit" && !recovery()) return;
        if (id && (view === "asset" || (view === "edit" && "kind" in (recovery()?.summary ?? {})))) {
          const d = await loadRecord(api, "assets", id);
          if (active && "dependent_versions" in d) material(d);
        } else if (id && (view === "library" || view === "edit")) {
          const d = await api.detail(id);
          if (active) display(d);
        } else if (view === "library") {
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
  }, [api, id, query, reload, view]);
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
  function navigate(destination: View, target = "", source?: RecordDetail) {
    if (locked) return;
    if (hasDrafts()) {
      if (
        !window.confirm(
          "Discard unsaved work in this tab? Check any unconfirmed request using its reference.",
        )
      )
        return;
      retain("create");
      retain("editing");
      retain("editing-numbers");
    }
    copy(source);
    visit(destination);
    material(undefined);
    go(target);
    retry(reload + 1);
    window.scrollTo(0, 0);
  }
  const item = asset ?? card;
  function tools(d: RecordDetail) {
    const summary = d.summary;
    const shared = "kind" in summary;
    const successor = shared
      ? summary.state === "approved" && d.actions.includes("successor")
      : summary.state === "published" && d.actions.includes("copy");
    return (
      <>
        <div className="tools">
          {author && summary.state === "draft" && d.actions.includes("edit") && (
            <Button
              disabled={locked}
              onClick={() => {
                visit("edit");
              }}
            >
              Edit draft
            </Button>
          )}
          {author && successor && (
            <Button
              disabled={locked}
              onClick={() => {
                navigate(shared ? "assets" : "cards", "", d);
              }}
            >
              Prepare successor
            </Button>
          )}
        </div>
        {d.blocks
          .filter((b) => b.code !== "role" && !b.hold_id)
          .map((b, i) => (
            <p key={i}>
              {b.action.replaceAll("_", " ")} · {issueText(b)}
            </p>
          ))}
        <Submit
          item={d}
          api={api}
          staff={staff}
          lock={lock}
          update={(next) => {
            if ("dependent_versions" in next) material(next);
            else display(next);
          }}
        />
      </>
    );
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
        <Button
          kind="quiet"
          onClick={() => {
            if (!hasDrafts() || window.confirm("Sign out and discard your unsaved work?")) signOut();
          }}
        >
          Sign out
        </Button>
      </header>
      <main id="main" tabIndex={-1}>
        <p className="hint">{staff.roles.map((r) => r.replaceAll("_", " ")).join(" · ")}</p>
        {created && created === id && <p role="status">Creation confirmed · {id}</p>}
        {view !== "library" && view !== "edit" && (
          <Button
            kind="quiet"
            disabled={locked}
            onClick={() => {
              navigate(view === "asset" || view === "assets" ? "shared" : "library");
            }}
          >
            Back to {view === "asset" || view === "assets" ? "shared material" : "library"}
          </Button>
        )}
        {id && view === "library" && (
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
        ) : view === "shared" ? (
          <SharedList
            api={api}
            open={(v) => {
              navigate("asset", v);
            }}
            start={
              author
                ? () => {
                    navigate("assets");
                  }
                : undefined
            }
          />
        ) : view === "access" && publisher ? (
          <Access api={api} staff={staff} lock={lock} />
        ) : view === "intake" && author ? (
          <Intake
            staff={staff}
            open={(v) => {
              navigate("library", v);
            }}
          />
        ) : (view === "cards" || view === "assets") && author ? (
          <Create
            resource={view}
            lock={lock}
            api={api}
            staff={staff}
            from={from}
            open={(v) => {
              confirmCreation(v);
              navigate(view === "cards" ? "library" : "asset", v);
            }}
          />
        ) : view === "edit" && item && author ? (
          <Editor
            initial={item}
            staff={staff}
            api={api}
            close={(record) => {
              navigate("dependent_versions" in record ? "asset" : "library", record.summary.version_id);
            }}
          />
        ) : ((view === "edit" || view === "intake" || view === "assets" || view === "cards") && !author) ||
          (view === "access" && !publisher) ? (
          <Button
            onClick={() => {
              navigate("library");
            }}
          >
            Access changed. Return to library
          </Button>
        ) : view === "asset" && asset ? (
          <>
            <SharedReading
              item={asset}
              api={api}
              open={(v) => {
                navigate("asset", v);
              }}
            />
            {tools(asset)}
          </>
        ) : view !== "library" ? (
          <p role="status">Loading…</p>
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
            {tools(card)}
            {author && <Rights key={id} api={api} staff={staff} card={card} update={display} lock={lock} />}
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
            <nav className="tools" aria-label="Staff work">
              {author && (
                <Button
                  onClick={() => {
                    navigate("cards");
                  }}
                >
                  New card
                </Button>
              )}
              <Button
                kind="other"
                onClick={() => {
                  navigate("shared");
                }}
              >
                Shared material
              </Button>
              {author && (
                <Button
                  kind="other"
                  onClick={() => {
                    navigate("intake");
                  }}
                >
                  Import drafts
                </Button>
              )}
              {publisher && (
                <Button
                  kind="other"
                  onClick={() => {
                    navigate("access");
                  }}
                >
                  Internal draft tests
                </Button>
              )}
            </nav>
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
