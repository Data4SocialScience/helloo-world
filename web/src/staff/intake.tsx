import { useState } from "react";
import { Button, TextField } from "../ui/controls";
import { Failure } from "./api";
import { issueText, type Schema, type Staff } from "./policy";
import { digest, refusal, uuidPattern, unknownResult } from "./writing";

type FileData = Schema["DraftFile"];
type Check = Schema["FileCheck"];
type Receipt = Schema["ImportReceipt"];
type Item = Schema["SelectedCard"];
const key = (row: Item) => JSON.stringify([row.card_id, row.version, row.fingerprint]);
function selection(rows: Item[]) {
  return (
    rows.length > 0 &&
    rows.every(
      (s) =>
        typeof s.card_id === "string" &&
        s.card_id.trim() &&
        Number.isSafeInteger(s.version) &&
        s.version > 0 &&
        digest.test(s.fingerprint),
    ) &&
    new Set(rows.map((s) => s.card_id)).size === rows.length
  );
}
export function complete(rows: Item[], check: Check) {
  const all = [...check.ready, ...check.held, ...check.unchanged];
  const keys = new Set(rows.map(key));
  return (
    digest.test(check.fingerprint) &&
    selection(rows) &&
    selection(all) &&
    !check.blocked.length &&
    !check.omitted.length &&
    check.issues.every((i) => i.severity === "information") &&
    all.length === rows.length &&
    all.every((s) => keys.has(key(s)))
  );
}
export function matchingReceipt(r: Receipt, staff: Staff, id: string, c?: Check) {
  if (
    r.author_id !== staff.staff_id ||
    r.receipt_id !== id ||
    !uuidPattern.test(id) ||
    !digest.test(r.fingerprint) ||
    !Number.isFinite(Date.parse(r.committed_at)) ||
    !selection(r.items.map((i) => i.source))
  )
    return false;
  return (
    (!c ||
      (r.fingerprint === c.fingerprint &&
        complete(
          r.items.map((i) => i.source),
          c,
        ))) &&
    r.items.every(
      (i) =>
        uuidPattern.test(i.version_id) &&
        uuidPattern.test(i.card_id) &&
        ["created", "unchanged"].includes(i.outcome) &&
        typeof i.held_at_import === "boolean" &&
        (!c ||
          ((i.outcome === "unchanged") === c.unchanged.some((s) => key(s) === key(i.source)) &&
            (i.outcome === "unchanged" ||
              i.held_at_import === c.held.some((s) => key(s) === key(i.source))))),
    )
  );
}
const max = 32 * 1024 * 1024;
export function parseFile(text: string) {
  const f = JSON.parse(text) as FileData;
  const d = f.dependencies;
  if (
    !selection(f.selection) ||
    typeof f.workbook_rows !== "string" ||
    !f.workbook_rows ||
    Object.keys(f).length !== 3 ||
    typeof d.rights_register !== "object" ||
    Array.isArray(d.rights_register) ||
    !Object.keys(d.rights_register).length ||
    Object.keys(d).length !== 8 ||
    ![d.cards, d.situations, d.sources, d.captures, d.codebook, d.inventory, d.bindings].every(Array.isArray)
  )
    throw Error();
  if (
    new TextEncoder().encode(
      JSON.stringify({ receipt_id: crypto.randomUUID(), checked_fingerprint: "0".repeat(64), file: f }),
    ).length > max
  )
    throw new Failure(413);
  return f;
}
// No live adapter until all three planned operations are enabled.
export interface Rehearsal {
  check: (file: FileData) => Promise<Check>;
  commit: (request: Schema["FileCommit"]) => Promise<Receipt>;
  lookup: (id: string) => Promise<Receipt>;
}
export function Intake({
  staff,
  fake,
  open,
}: {
  staff: Staff;
  fake?: Rehearsal;
  open: (id: string) => void;
}) {
  const [file, setFile] = useState<FileData>();
  const [report, show] = useState<Check>();
  const [receipt, record] = useState<Receipt>();
  const [id, reference] = useState("");
  const [original, fingerprint] = useState("");
  const [message, say] = useState("");
  const [busy, wait] = useState(false);
  const [phase, set] = useState<"new" | "uncertain" | "missing" | "replay" | "stop">("new");
  if (!staff.roles.includes("author")) return null;
  async function choose(input: File) {
    wait(true);
    setFile(undefined);
    show(undefined);
    if (phase === "new") reference("");
    record(undefined);
    try {
      if (input.size > max) throw new Failure(413);
      const data = parseFile(new TextDecoder("utf-8", { fatal: true }).decode(await input.arrayBuffer()));
      setFile(data);
      say("File selected. Nothing sent.");
    } catch (e) {
      say(
        refusal(e) || "Choose one complete UTF-8 DraftFile JSON export with its inventory and dependencies.",
      );
    } finally {
      wait(false);
    }
  }
  async function check() {
    if (!file || !fake || busy) return;
    wait(true);
    try {
      const result = await fake.check(file);
      const ok = complete(file.selection, result);
      if (phase === "missing" && (!ok || result.fingerprint !== (report?.fingerprint ?? original))) {
        set("stop");
        say("File or checks changed. Stop and reconcile the original receipt.");
        return;
      }
      show(result);
      if (ok) {
        if (phase === "missing") set("replay");
        else reference(crypto.randomUUID());
      }
      say(
        ok
          ? "Checked. Nothing imported."
          : "Blocked. Correct the original selection outside the app and check the whole file again.",
      );
    } catch (e) {
      say(refusal(e) || "Check unavailable. Nothing imported.");
    } finally {
      wait(false);
    }
  }
  async function send(lookup: boolean) {
    if (!fake || busy || !uuidPattern.test(id)) return;
    wait(true);
    try {
      let result: Receipt;
      if (lookup) result = await fake.lookup(id);
      else {
        if (!file || !report || !complete(file.selection, report) || !["new", "replay"].includes(phase))
          return;
        set("uncertain");
        result = await fake.commit({ file, receipt_id: id, checked_fingerprint: report.fingerprint });
      }
      if (!matchingReceipt(result, staff, id, report)) throw Error();
      record(result);
      say("Receipt confirmed. Drafts only. Current holds may differ.");
    } catch (e) {
      if (lookup && e instanceof Failure && e.status === 404) {
        set("missing");
        say(
          "Receipt missing. Recheck the original file under its original reference. Do not start a new import.",
        );
      } else if (!lookup && refusal(e)) {
        set("stop");
        say(refusal(e));
      } else {
        set("uncertain");
        say(unknownResult + " Look up this receipt.");
      }
    } finally {
      wait(false);
    }
  }
  return (
    <section className="paper">
      <h1>Import drafts</h1>
      <p className="warn">
        Import isn’t available yet.{" "}
        {fake ? "Practice only. All responses are simulated." : "No file will be sent."}
      </p>
      <p>
        Keep external work frozen until receipt. Report concerns on existing cards to a clinician immediately.
        A file check never places a hold.
      </p>
      <p role="status">{busy ? "Checking…" : message}</p>
      {report && (
        <p>
          Keep the checked fingerprint with the receipt · <code>{report.fingerprint}</code>
        </p>
      )}
      {!receipt && (phase === "new" || (phase === "missing" && !file)) && (
        <div>
          {phase === "missing" && (
            <TextField
              label="Original checked fingerprint"
              value={original}
              disabled={busy}
              onChange={(e) => {
                fingerprint(e.target.value);
              }}
            />
          )}
          <p>
            Provide the complete export, including original cards, situations, sources, captures, codebook,
            rights register, editor inventory and question bindings.
          </p>
          <>
            <label>
              Prepared draft file (JSON, 32 MiB including request)
              <input
                type="file"
                accept=".json"
                disabled={busy || !fake || (phase === "missing" ? !digest.test(original) : !file && !!id)}
                onChange={(e) => {
                  const input = e.target.files?.[0];
                  e.target.value = "";
                  if (input) void choose(input);
                }}
              />
            </label>
            {!file && phase === "new" && (
              <TextField
                label="Previous receipt reference"
                disabled={!fake || busy}
                value={id}
                onChange={(e) => {
                  reference(e.target.value);
                }}
              />
            )}
          </>
        </div>
      )}
      {file && (
        <>
          <h2>{file.selection.length} selected</h2>
          {file.selection.map((s) => (
            <p key={key(s)}>
              {s.card_id} · Version {s.version}
            </p>
          ))}
          {!receipt && ((!report && phase === "new") || phase === "missing") && (
            <Button disabled={busy} onClick={() => void check()}>
              Check entire file
            </Button>
          )}
        </>
      )}
      {report && (
        <>
          <h2>File check</h2>
          {(["ready", "held", "unchanged", "blocked", "omitted"] as const).map((group) => (
            <p key={group}>
              {group} · {report[group].length} {report[group].map((i) => i.card_id).join(", ")}
            </p>
          ))}
          <p>Held items remain restricted. No approval transfers.</p>
          {report.issues.map((i, n) => (
            <article key={n}>
              {i.external_id} · {i.affected_cards?.join(", ")} · Row {i.row ?? "unknown"} · {i.pointer} ·{" "}
              {i.code.replaceAll("_", " ")} · {issueText(i)}
            </article>
          ))}
        </>
      )}
      {id && (
        <p>
          Keep this reference with the private inventory · <code>{id}</code>
        </p>
      )}
      {file &&
        report &&
        complete(file.selection, report) &&
        !receipt &&
        (phase === "new" || phase === "replay") && (
          <Button disabled={busy} onClick={() => void send(false)}>
            {phase === "replay" ? "Replay identical request" : "Confirm draft import"} ·{" "}
            {file.selection.length}
          </Button>
        )}
      {!receipt && uuidPattern.test(id) && (!file || phase === "uncertain" || phase === "stop") && (
        <Button disabled={busy} onClick={() => void send(true)}>
          Look up receipt
        </Button>
      )}
      {receipt && (
        <>
          <p>{receipt.committed_at}</p>
          {receipt.items.map((i) => (
            <Button
              key={key(i.source)}
              onClick={() => {
                open(i.version_id);
              }}
            >
              {i.source.card_id} · {i.outcome} · {i.held_at_import ? "Held at import" : "No hold at import"}
            </Button>
          ))}
        </>
      )}
    </section>
  );
}
