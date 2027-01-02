import { useEffect, useState } from "react";
import { Button } from "../ui/controls";
import type { Api } from "./api";
import type { Schema } from "./policy";
import { loadRecord, same, type Asset } from "./writing";

export async function pages<T>(api: Api, path: string) {
  const rows: T[] = [];
  const seen = new Set<string>();
  let cursor: string | null = null;
  do {
    const url =
      path + (cursor ? (path.includes("?") ? "&" : "?") + "cursor=" + encodeURIComponent(cursor) : "");
    const page: { items: T[]; next_cursor: string | null } = await api.read(url);
    rows.push(...page.items);
    cursor = page.next_cursor;
    if (cursor !== null) {
      if (!cursor || seen.has(cursor)) throw Error();
      seen.add(cursor);
    }
  } while (cursor !== null);
  return rows;
}
export function Catalog<T>({
  api,
  kind,
  label,
  select,
  describe,
}: {
  api: Api;
  kind: Schema["CatalogPage"]["kind"];
  label: string;
  select: (entry: T) => void;
  describe: (entry: T) => string;
}) {
  const [list, show] = useState<T[]>();
  const [error, fail] = useState(false);
  const [turn, retry] = useState(0);
  useEffect(() => {
    let active = true;
    void pages<T>(api, "catalog?kind=" + kind).then(
      (rows) => {
        if (active) show(rows);
      },
      () => {
        if (active) fail(true);
      },
    );
    return () => {
      active = false;
    };
  }, [api, kind, turn]);
  if (error)
    return (
      <Button
        onClick={() => {
          fail(false);
          retry(turn + 1);
        }}
      >
        Reload {label}
      </Button>
    );
  return (
    <label>
      {label}
      <select
        value=""
        onChange={(e) => {
          const row = list?.[Number(e.target.value)];
          if (row && e.target.value) select(row);
        }}
      >
        <option value="">
          {!list ? "Loading…" : list.some(describe) ? "Choose one" : "None registered"}
        </option>
        {list?.map(
          (item, i) =>
            describe(item) && (
              <option key={i} value={i}>
                {describe(item)}
              </option>
            ),
        )}
      </select>
    </label>
  );
}
export const kinds: Schema["ReviewKind"][] = [
  "question",
  "goal_template",
  "template",
  "bundle_entry",
  "referral_contact",
  "rule",
];
export function SharedList({
  api,
  open,
  start,
}: {
  api: Api;
  open: (id: string) => void;
  start?: () => void;
}) {
  const [kind, pick] = useState("");
  const [cursor, page] = useState("");
  const [data, show] = useState<Schema["ReviewList"]>();
  const [error, fail] = useState(false);
  const [turn, retry] = useState(0);
  useEffect(() => {
    let active = true;
    const q = new URLSearchParams({ limit: "10" });
    if (kind) q.set("kind", kind);
    if (cursor) q.set("cursor", cursor);
    void api.read<Schema["ReviewList"]>("assets?" + q.toString()).then(
      (d) => {
        if (active) show(d);
      },
      () => {
        if (active) fail(true);
      },
    );
    return () => {
      active = false;
    };
  }, [api, kind, cursor, turn]);
  function go(next = "") {
    show(undefined);
    fail(false);
    page(next);
    retry(turn + 1);
  }
  return (
    <section>
      <h1>Shared material</h1>
      <p>
        Check each use on its card. Approval applies to a future release and leaves the running bundle
        unchanged.
      </p>
      <div className="tools">
        {start && <Button onClick={start}>New shared draft</Button>}
        <label>
          Material type
          <select
            value={kind}
            onChange={(e) => {
              pick(e.target.value);
              go();
            }}
          >
            <option value="">All types</option>
            {kinds.map((k) => (
              <option key={k} value={k}>
                {k.replaceAll("_", " ")}
              </option>
            ))}
          </select>
        </label>
      </div>
      {error ? (
        <Button
          onClick={() => {
            go(cursor);
          }}
        >
          Reload material
        </Button>
      ) : !data ? (
        <p>Loading…</p>
      ) : (
        <>
          {!data.items.length && <p>No matching material.</p>}
          {data.items.map((item) => (
            <article key={item.version_id}>
              <Button
                onClick={() => {
                  open(item.version_id);
                }}
              >
                {item.key} · Version {item.version}
              </Button>
              <p>
                {item.kind.replaceAll("_", " ")} · {item.state.replaceAll("_", " ")} ·{" "}
                {item.required_role.replaceAll("_", " ")} ·{" "}
                {item.next_check_date ?? item.review_date ?? "No date"}
              </p>
            </article>
          ))}
          {cursor && (
            <Button
              onClick={() => {
                go();
              }}
            >
              First page
            </Button>
          )}
          {data.next_cursor && (
            <Button
              onClick={() => {
                go(data.next_cursor ?? "");
              }}
            >
              More material
            </Button>
          )}
        </>
      )}
    </section>
  );
}
export function SharedReading({ item, open, api }: { item: Asset; open: (id: string) => void; api: Api }) {
  const [other, compare] = useState<Asset>();
  const [message, say] = useState("");
  async function read(id: string) {
    compare(undefined);
    say("Loading comparison…");
    try {
      const result = await loadRecord(api, "assets", id);
      if (!("dependent_versions" in result) || result.summary.asset_id !== item.summary.asset_id)
        throw Error();
      compare(result);
      say("");
    } catch {
      say("Comparison unavailable. Open the other version to check it.");
    }
  }
  const s = item.summary;
  return (
    <section>
      <h1>
        {s.key} · Version {s.version}
      </h1>
      <p>
        {s.state.replaceAll("_", " ")} · {item.fields.category.replaceAll("_", " ")} · Requires{" "}
        {s.required_role.replaceAll("_", " ")} · Due {s.next_check_date ?? s.review_date ?? "not set"}
      </p>
      <p>
        {s.synthetic ? "Synthetic" : "Not synthetic"} · {s.placeholder ? "Placeholder" : "No placeholder"}
      </p>
      <article>
        <h2>Exact wording and settings</h2>
        {Object.entries(item.fields).map(([k, v]) => (
          <div key={k}>
            <b>{k.replaceAll("_", " ")}</b>
            <pre>{typeof v === "string" ? v : JSON.stringify(v, null, 2)}</pre>
          </div>
        ))}
      </article>
      <h2>Dependent versions</h2>
      <p>{item.dependent_versions.join(", ") || "None listed"}</p>
      <p>A successor leaves these links unchanged. Approval alone does not change the running bundle.</p>
      {item.versions
        .filter((v) => v.version_id !== s.version_id)
        .map((v) => (
          <div key={v.version_id} className="tools">
            <Button
              onClick={() => {
                open(v.version_id);
              }}
            >
              Read version {v.version}
            </Button>
            <Button
              kind="other"
              disabled={message === "Loading comparison…"}
              onClick={() => void read(v.version_id)}
            >
              Compare with version {v.version}
            </Button>
          </div>
        ))}
      <p role="status">{message}</p>
      {other && (
        <article>
          <h2>
            Version {other.summary.version} compared with {s.version}
          </h2>
          {same(other.fields, item.fields)
            ? "No field changes."
            : [...new Set([...Object.keys(item.fields), ...Object.keys(other.fields)])].map((name) => {
                const k = name as keyof Schema["ReviewFields"];
                return (
                  !same(other.fields[k], item.fields[k]) && (
                    <div key={k}>
                      <h3>{k.replaceAll("_", " ")}</h3>
                      <div className="pair">
                        <pre>
                          Then ·{" "}
                          {other.fields[k] === undefined
                            ? "Absent"
                            : JSON.stringify(other.fields[k], null, 2)}
                        </pre>
                        <pre>
                          Now ·{" "}
                          {item.fields[k] === undefined ? "Removed" : JSON.stringify(item.fields[k], null, 2)}
                        </pre>
                      </div>
                    </div>
                  )
                );
              })}
        </article>
      )}
      <h2>History</h2>
      {item.history.map((e) => (
        <p key={e.event_id}>
          {e.at} · {e.action.replaceAll("_", " ")} · {e.staff_id ?? e.actor} · {e.reason}
        </p>
      ))}
    </section>
  );
}
