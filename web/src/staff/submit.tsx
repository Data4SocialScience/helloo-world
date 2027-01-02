import { useRef, useState } from "react";
import { Button, TextField } from "../ui/controls";
import { checklist, dependencyChecks } from "./card-fields";
import { guard, today, type Schema } from "./policy";
import { recall, remember } from "./unsent";
import {
  assetMoves,
  loadRecord,
  refusal,
  unchanged,
  unknownResult,
  validRecord,
  type Context,
  type RecordDetail,
} from "./writing";

const names = {
  submit: "Submit for review",
  request_changes: "Request changes",
  approve: "Approve for next release",
  return_to_draft: "Return to draft",
};
type Action = keyof typeof names;
function moves(item: RecordDetail, staff: Context["staff"]): Action[] {
  if ("dependent_versions" in item) return assetMoves(item, staff).filter((m): m is Action => m in names);
  return staff.roles.includes("author") &&
    item.summary.state === "draft" &&
    item.actions.includes("submit") &&
    !checklist(item.fields).length &&
    !dependencyChecks(item.fields, item.questions).length
    ? ["submit"]
    : [];
}
export function Submit({
  item,
  api,
  staff,
  update,
  lock,
}: Context & { item: RecordDetail; update: (d: RecordDetail) => void; lock: (v: boolean) => void }) {
  const [choice, pick] = useState<Action>();
  const [message, say] = useState("");
  const [reason, write] = useState("");
  const [date, schedule] = useState("");
  const [unknown, check] = useState(false);
  const [busy, wait] = useState(false);
  const pending = useRef(false);
  const s = item.summary;
  const resource = "kind" in s ? "assets" : "cards";
  const available = moves(item, staff);
  const key = (a: Action) => s.version_id + "/" + a;
  const contact = "kind" in s && s.kind === "referral_contact";
  function end() {
    pick(undefined);
    lock(false);
    check(false);
    schedule("");
  }
  async function send() {
    if (pending.current || !choice) return;
    pending.current = true;
    wait(true);
    let posted = false;
    try {
      const latest = await loadRecord(api, resource, s.version_id);
      if (unknown || !unchanged(item, latest) || !moves(latest, staff).includes(choice)) {
        say(
          unknown
            ? "Current record loaded. Check its history before deciding again."
            : "Record changed. Check it again. Nothing sent.",
        );
        api.checkedHistory();
        end();
        update(latest);
        return;
      }
      const move: Schema["ReviewMove"] = { action: choice, expected: guard(s) };
      if (reason.trim()) move.reason = reason.trim();
      if (choice === "approve") {
        if (date <= today()) {
          say("Choose a future date.");
          return;
        }
        if (contact) move.next_check_date = date;
        else move.review_date = date;
      }
      posted = true;
      const result = await api.write<RecordDetail>(
        resource + "/" + s.version_id + "/transition",
        move,
        staff,
      );
      if (
        !validRecord(result, s.version_id) ||
        result.summary.revision !== s.revision + 1 ||
        result.summary.state !==
          (choice === "submit" ? "in_review" : choice === "approve" ? "approved" : "draft")
      )
        throw Error();
      api.checkedHistory();
      remember(key(choice), "");
      say("Recorded · " + result.summary.state.replaceAll("_", " "));
      end();
      update(result);
    } catch (e) {
      if (!posted) {
        say(unknown ? unknownResult : "Couldn’t check this version. Nothing sent.");
      } else if (refusal(e)) {
        say(refusal(e));
        end();
      } else {
        say(unknownResult);
        check(true);
      }
    } finally {
      pending.current = false;
      wait(false);
    }
  }
  return (
    <section>
      <p role="status">{message}</p>
      {!choice ? (
        <div className="tools">
          {available.map((a) => (
            <Button
              key={a}
              onClick={() => {
                write(recall(key(a)));
                pick(a);
                lock(true);
                say("");
              }}
            >
              {names[a]}
            </Button>
          ))}
        </div>
      ) : (
        <article>
          <h2>
            {names[choice]} · Version {s.version}
          </h2>
          {unknown ? (
            <Button disabled={busy} onClick={() => void send()}>
              Check again
            </Button>
          ) : (
            <>
              {choice === "submit" && (
                <p>Freeze these saved fields for review. This does not approve linked material.</p>
              )}
              {choice === "approve" ? (
                <TextField
                  label={contact ? "Next check date" : "Review date"}
                  type="date"
                  disabled={busy}
                  value={date}
                  onChange={(e) => {
                    schedule(e.target.value);
                  }}
                />
              ) : (
                <TextField
                  label={choice === "submit" ? "Note for reviewer (optional)" : "Reason"}
                  disabled={busy}
                  maxLength={500}
                  value={reason}
                  onChange={(e) => {
                    write(e.target.value);
                    remember(key(choice), e.target.value);
                  }}
                />
              )}
              <Button kind="other" disabled={busy} onClick={end}>
                Cancel
              </Button>
              <Button
                disabled={
                  busy || (choice === "approve" ? date <= today() : choice !== "submit" && !reason.trim())
                }
                onClick={() => void send()}
              >
                Confirm {names[choice].toLowerCase()}
              </Button>
            </>
          )}
        </article>
      )}
    </section>
  );
}
