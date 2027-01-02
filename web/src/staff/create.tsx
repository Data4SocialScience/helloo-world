import { useState } from "react";
import { Button, TextField } from "../ui/controls";
import { Failure } from "./api";
import { Catalog } from "./catalog";
import { guard, type Schema } from "./policy";
import { restore, retain } from "./unsent";
import {
  loadRecord,
  refusal,
  unchanged,
  unknownResult,
  validRecord,
  type Context,
  type RecordDetail,
} from "./writing";

type Start = {
  title: string;
  min: string;
  max: string;
  category: string;
  placeholder: string;
  synthetic: string;
  entry?: Schema["RegistryEntry"];
  from?: RecordDetail;
  resource: "cards" | "assets";
  request_id: string;
  pending: boolean;
};
export function creation() {
  return restore<Start>("create");
}
export function Create({
  api,
  staff,
  resource,
  from,
  lock,
  open,
}: Context & {
  resource: Start["resource"];
  from?: RecordDetail;
  lock: (busy: boolean) => void;
  open: (id: string) => void;
}) {
  const [form, set] = useState<Start>(
    () =>
      creation() ?? {
        title: "",
        min: "",
        max: "",
        category: "",
        placeholder: "",
        synthetic: "",
        from,
        resource,
        request_id: crypto.randomUUID(),
        pending: false,
      },
  );
  const [busy, wait] = useState(false);
  const [message, say] = useState("");
  const [retry, replay] = useState(false);
  const [stop, halt] = useState(false);
  const previous = form.from;
  const s = previous?.summary;
  const fields = previous?.fields;
  const asset = resource === "assets";
  const entry = form.entry;
  const min = Number(form.min),
    max = Number(form.max);
  const valid =
    !!previous ||
    (form.placeholder &&
      form.synthetic === "yes" &&
      (asset
        ? entry && entry.kind !== "rule"
        : form.title.trim() &&
          form.category &&
          Number.isInteger(min) &&
          Number.isInteger(max) &&
          min >= 60 &&
          max <= 191 &&
          max >= min));
  function change(patch: Partial<Start>) {
    const next = { ...form, ...patch };
    retain("create", next);
    set(next);
  }
  function finish(id: string) {
    retain("create");
    api.checkedHistory();
    open(id);
  }
  async function send(lookup: boolean) {
    if (busy || !valid || stop) return;
    wait(true);
    lock(true);
    say("");
    let sent = false;
    try {
      if (lookup) {
        const receipt = await api.read<Schema["CreationReceipt"]>("creations/" + form.request_id);
        if (receipt.request_id !== form.request_id || receipt.resource !== (asset ? "asset" : "card"))
          throw Error();
        const record = await loadRecord(api, resource, receipt.version_id);
        finish(record.summary.version_id);
        return;
      }
      if (previous && !unchanged(previous, await loadRecord(api, resource, previous.summary.version_id))) {
        say("The original changed. Open it again and review the latest version.");
        return;
      }
      const flags = {
        request_id: form.request_id,
        synthetic: s?.synthetic ?? true,
        placeholder: s?.placeholder ?? form.placeholder === "yes",
      };
      let body: Schema["CardStart"] | Schema["ReviewStart"];
      if (asset) {
        if (s && "kind" in s && fields && "key" in fields)
          body = { ...flags, kind: s.kind, fields, predecessor: guard(s) };
        else if (entry)
          body = { ...flags, kind: entry.kind, fields: { key: entry.key, category: entry.category } };
        else return;
      } else if (s && fields && "claims" in fields) {
        const { title, content_class, age_min_months, age_max_months } = fields;
        body = { ...flags, title, content_class, age_min_months, age_max_months, copy_from: guard(s) };
      } else
        body = {
          ...flags,
          title: form.title,
          content_class: Number(form.category),
          age_min_months: min,
          age_max_months: max,
        };
      change({ pending: true });
      sent = true;
      replay(false);
      const result = await api.write<RecordDetail>(resource, body, staff);
      if (
        !validRecord(result, result.summary.version_id) ||
        result.summary.state !== "draft" ||
        result.summary.synthetic !== flags.synthetic ||
        result.summary.placeholder !== flags.placeholder ||
        result.summary.version_id === s?.version_id ||
        asset !== "kind" in result.summary
      )
        throw Error();
      finish(result.summary.version_id);
    } catch (e) {
      if (lookup && e instanceof Failure && e.status === 404) {
        replay(true);
        say("No receipt found. Only resend this exact request with the same reference.");
      } else if (sent && refusal(e)) {
        if (e instanceof Failure && e.reused) halt(true);
        else change({ pending: false });
        say(refusal(e));
      } else say(lookup || sent ? unknownResult : "Couldn’t check the original. Nothing sent.");
    } finally {
      wait(false);
      lock(false);
    }
  }
  return (
    <section className="paper author">
      <h1>{previous ? "Prepare successor" : asset ? "New shared draft" : "New card"}</h1>
      <p>Practice with invented material only. Keep this tab open until the draft is confirmed.</p>
      <fieldset disabled={busy || form.pending}>
        {previous ? (
          <p>
            Copy {"title" in previous.fields ? previous.fields.title : previous.fields.key} · Version{" "}
            {previous.summary.version}. Existing use, restrictions, contributors and permanent flags stay in
            place. Approval does not transfer.
          </p>
        ) : (
          <>
            {asset ? (
              <>
                <Catalog<Schema["RegistryEntry"]>
                  api={api}
                  kind="registry"
                  label="Registered key"
                  select={(value) => {
                    change({ entry: value });
                  }}
                  describe={(r) => r.key + " · " + r.kind.replaceAll("_", " ")}
                />
                <p>
                  {entry?.key} · {entry?.category} {entry?.kind === "rule" && "Rule editing is unavailable."}
                </p>
              </>
            ) : (
              <>
                <TextField
                  label="Card title"
                  value={form.title}
                  onChange={(e) => {
                    change({ title: e.target.value });
                  }}
                />
                <label>
                  Content class
                  <select
                    value={form.category}
                    onChange={(e) => {
                      change({ category: e.target.value });
                    }}
                  >
                    <option value="">Choose a class</option>
                    {[1, 2, 3, 4, 5].map((n) => (
                      <option key={n}>{n}</option>
                    ))}
                  </select>
                </label>
                <div className="pair">
                  <TextField
                    label="Minimum age in months"
                    inputMode="numeric"
                    value={form.min}
                    onChange={(e) => {
                      change({ min: e.target.value });
                    }}
                  />
                  <TextField
                    label="Maximum age in months"
                    inputMode="numeric"
                    value={form.max}
                    onChange={(e) => {
                      change({ max: e.target.value });
                    }}
                  />
                </div>
                <p>Use whole months from 60 to 191. The minimum cannot exceed the maximum.</p>
              </>
            )}
            <label>
              Permanent placeholder flag
              <select
                value={form.placeholder}
                onChange={(e) => {
                  change({ placeholder: e.target.value });
                }}
              >
                <option value="">Choose</option>
                <option value="yes">Placeholder</option>
                <option value="no">No placeholder</option>
              </select>
            </label>
            <label>
              <input
                type="checkbox"
                checked={form.synthetic === "yes"}
                onChange={(e) => {
                  change({ synthetic: e.target.checked ? "yes" : "" });
                }}
              />{" "}
              Permanently mark as synthetic. This prevents approval.
            </label>
          </>
        )}
      </fieldset>
      <p>
        Creation reference · <code>{form.request_id}</code>
      </p>
      <p role="status">{busy ? "Checking…" : message || (form.pending ? unknownResult : "Nothing sent.")}</p>
      {!stop &&
        (!form.pending || retry ? (
          <Button disabled={busy || !valid} onClick={() => void send(false)}>
            {retry ? "Resend identical request" : "Create draft"}
          </Button>
        ) : (
          <Button disabled={busy} onClick={() => void send(true)}>
            Check creation receipt
          </Button>
        ))}
    </section>
  );
}
