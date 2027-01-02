import { useEffect, useEffectEvent, useRef, useState } from "react";
import { Button } from "../ui/controls";
import { Failure } from "./api";
import { CardFieldsEditor, structuralErrors } from "./card-fields";
import { AssetFields, invalidAsset } from "./material";
import { guard, type Schema } from "./policy";
import { restore, retain } from "./unsent";
import {
  loadRecord,
  mergeFields,
  refusal,
  same,
  unknownResult,
  validSave,
  type Context,
  type Fields,
  type RecordDetail,
} from "./writing";

type Buffer = { base: RecordDetail; fields: Fields };
type Props = Context & { initial: RecordDetail; close: (record: RecordDetail) => void };
const key = "editing";
export function recovery() {
  return restore<Buffer>(key)?.base;
}
export function Editor({ initial, api, staff, close }: Props) {
  const [draft, update] = useState<Buffer>(
    () => restore<Buffer>(key) ?? { base: initial, fields: initial.fields },
  );
  const { base, fields } = draft;
  const [current, compare] = useState<RecordDetail>(() => initial);
  const [paused, pause] = useState(() => !!recovery());
  const [problem, say] = useState(() =>
    recovery() ? "Recovered unsaved work. Compare it with the saved record before continuing." : "",
  );
  const [issues, mark] = useState<Schema["StaffIssue"][]>([]);
  const [selected, choose] = useState<string[]>([]);
  const [busy, wait] = useState(false);
  const [uncertain, check] = useState(false);
  const [manual, explicit] = useState(false);
  const pending = useRef(false);
  const mounted = useRef(true);
  useEffect(
    () => () => {
      mounted.current = false;
    },
    [],
  );
  const s = base.summary;
  const path = "claims" in fields ? "cards" : "assets";
  const dirty = !same(fields, base.fields);
  const errors = "claims" in fields ? structuralErrors(fields) : invalidAsset(fields);
  function edit(value: Fields) {
    const next = { base, fields: value };
    retain(key, next);
    update(next);
    if (!manual) {
      say("");
      mark([]);
    }
  }
  async function reload() {
    if (pending.current) return;
    pending.current = true;
    wait(true);
    try {
      const latest = await loadRecord(api, path, s.version_id);
      if (!mounted.current) return;
      compare(latest);
      choose([]);
      pause(true);
      check(false);
      api.checkedHistory();
      say("Current record loaded. Compare your work before continuing.");
    } catch {
      say("Couldn’t read the saved version. Your edits remain here. Check again.");
      check(true);
    } finally {
      pending.current = false;
      wait(false);
    }
  }
  async function save() {
    if (pending.current || paused || uncertain || !dirty || errors.length) return;
    pending.current = true;
    wait(true);
    say("");
    mark([]);
    try {
      const result = await api.write<RecordDetail>(
        path + "/" + s.version_id,
        { expected: guard(s), fields },
        staff,
        "PUT",
      );
      if (!mounted.current) return;
      if (!validSave(base, result, fields)) throw new Failure();
      api.checkedHistory();
      // The acknowledgement belongs to the sent snapshot, never to newer typing.
      const latest = restore<Buffer>(key)?.fields ?? fields;
      const next = { base: result, fields: latest };
      retain(key, same(latest, result.fields) ? undefined : next);
      update(next);
      compare(result);
      explicit(false);
      if (!result.actions.includes("edit")) {
        pause(true);
        say("Editing is no longer available.");
      }
    } catch (e) {
      if (!mounted.current) return;
      explicit(true);
      if (e instanceof Failure && e.status === 409) {
        pending.current = false;
        check(true);
        say("The saved draft changed. Loading the current version.");
        await reload();
      } else if (refusal(e)) {
        if (e instanceof Failure) mark(e.issues);
        say("Not saved. " + refusal(e));
      } else {
        check(true);
        say(unknownResult);
      }
    } finally {
      pending.current = false;
      wait(false);
    }
  }
  const autosave = useEffectEvent(() => void save());
  useEffect(() => {
    if (!dirty || manual || paused || busy || uncertain || errors.length) return;
    const timer = setTimeout(autosave, 1200);
    return () => {
      clearTimeout(timer);
    };
  }, [draft, dirty, manual, paused, busy, uncertain, errors.length]);
  function finish() {
    if (
      busy ||
      ((dirty || uncertain || paused) &&
        !window.confirm("Discard this tab’s edits? An unconfirmed save may still have reached the server."))
    )
      return;
    retain(key);
    retain("editing-numbers");
    close(current);
  }
  const editable = current.summary.state === "draft" && current.actions.includes("edit");
  function resolve() {
    const next = { base: current, fields: mergeFields(current.fields, fields, selected) };
    retain(key, same(next.fields, current.fields) ? undefined : next);
    update(next);
    pause(false);
    choose([]);
    explicit(true);
    mark([]);
    say("Review your selection and save explicitly.");
  }
  const keys = [
    ...new Set([...Object.keys(base.fields), ...Object.keys(fields), ...Object.keys(current.fields)]),
  ];
  const status = busy
    ? "Saving or checking…"
    : problem ||
      (dirty ? "Not saved" + (errors.length ? " · " + errors.join(" ") : "") : "Saved at " + base.saved_at);
  return (
    <section className="author">
      <h1>
        {"title" in fields ? fields.title : fields.key} · Version {s.version}
      </h1>
      <p>
        Permanent flags · {s.synthetic ? "Synthetic" : "Not synthetic"} ·{" "}
        {s.placeholder ? "Placeholder" : "No placeholder"}
      </p>
      <div className="paper">
        <p role="status">{status}</p>
        {(dirty || uncertain || paused) && (
          <p>Keep this tab open. Reloading or leaving can lose unsaved text.</p>
        )}
        <div className="tools">
          {uncertain ? (
            <Button disabled={busy} onClick={() => void reload()}>
              Check saved version
            </Button>
          ) : (
            !paused && (
              <Button disabled={busy || !dirty || !!errors.length} onClick={() => void save()}>
                Save now
              </Button>
            )
          )}
          <Button kind="other" disabled={busy} onClick={finish}>
            {dirty || paused || uncertain ? "Discard edits and return" : "Return to saved version"}
          </Button>
        </div>
      </div>
      {paused ? (
        <>
          <h2>Compare versions</h2>
          <p>
            {editable
              ? "Choose whole fields to reapply. Each selected list replaces the saved list."
              : "This version cannot be edited. Both copies are read-only."}
          </p>
          {keys.map((k) => {
            const values = [base.fields, fields, current.fields].map(
              (f) => (f as Record<string, unknown>)[k],
            );
            if (same(values[0], values[1]) && same(values[1], values[2])) return null;
            return (
              <article key={k}>
                <h3>{k.replaceAll("_", " ")}</h3>
                <div className="columns">
                  {["Original", "Your unsaved draft", "Current saved draft"].map((title, i) => (
                    <div key={title}>
                      <b>{title}</b>
                      <pre>
                        {values[i] === undefined ? "Absent or removed" : JSON.stringify(values[i], null, 2)}
                      </pre>
                    </div>
                  ))}
                </div>
                {editable && !same(values[1], values[2]) && (
                  <label>
                    <input
                      type="checkbox"
                      checked={selected.includes(k)}
                      onChange={(e) => {
                        choose(e.target.checked ? [...selected, k] : selected.filter((x) => x !== k));
                      }}
                    />{" "}
                    Reapply my {k.replaceAll("_", " ")}
                  </label>
                )}
              </article>
            );
          })}
          {editable && (
            <Button disabled={busy || (!selected.length && !same(fields, current.fields))} onClick={resolve}>
              Review selected edits
            </Button>
          )}
        </>
      ) : "claims" in fields ? (
        <CardFieldsEditor fields={fields} change={edit} api={api} issues={issues} />
      ) : "kind" in s ? (
        <AssetFields fields={fields} change={edit} api={api} kind={s.kind} />
      ) : null}
    </section>
  );
}
