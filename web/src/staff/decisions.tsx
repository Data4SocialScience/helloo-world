import { useRef, useState, useLayoutEffect } from "react";
import { Button, TextField, SelectField, Notice } from "../ui/controls";
import { remember, recall } from "./unsent";
import { Failure, type Api } from "./api";
import {
  allowed,
  classes,
  guard,
  issueText,
  labels,
  openHolds,
  states,
  today,
  type Action,
  type Detail,
  type Move,
  type Staff,
} from "./policy";

const effect: Record<Action, string> = {
  approve: "Records approval of these exact words. Nothing starts serving.",
  request_changes: "Reopens this draft for the author.",
  return_to_draft: "Voids approval. The card needs a fresh review.",
  publish: "Starts serving this version. No earlier publication is listed.",
  withdraw: "Stops use immediately and permanently. Earlier replies remain in history.",
  hold: "Stops every version of this card, including future versions.",
  lift_hold: "Resolves only this concern. Use may resume if no other restriction applies.",
  classify: "Changes how withdrawal is recorded. Material expiry can trigger family notices.",
  confirm_class: "Confirms the proposed classification.",
};

interface Props {
  card: Detail;
  staff: Staff;
  api: Api;
  update: (card: Detail) => void;
  lock: (busy: boolean) => void;
}
export function Decisions({ card, staff, api, update, lock }: Props) {
  const [action, choose] = useState<Action>();
  const [reason, write] = useState("");
  const [date, setDate] = useState("");
  const [classification, setClass] = useState("");
  const [hold, setHold] = useState("");
  const [message, say] = useState("");
  const [unknown, uncertain] = useState(false);
  const [busy, wait] = useState(false);
  const pending = useRef(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const trigger = useRef<string>("");
  useLayoutEffect(() => {
    if (action) heading.current?.focus();
    else if (trigger.current) (document.getElementById(trigger.current) ?? heading.current)?.focus();
  }, [action]);
  const s = card.summary;
  const choices = allowed(card, staff);
  const needsReason = action !== "approve" && action !== "publish";
  const needsClass =
    action === "withdraw" || action === "classify" || (action === "approve" && !!s.serving_version_id);
  const expiry = card.history.some((h) => h.classification?.startsWith("expired_"));
  // DECISION_PENDING: D17. No clinical downgrade, guessed replacement or automatic confirmation.
  const options = expiry
    ? ["expired_no_change", "expired_material"]
    : action === "withdraw"
      ? ["error", "safety", "evidence"]
      : ["superseded_minor", "superseded_material", "error", "safety", "evidence"];
  const reasonKey = (a: Action, issue = "") => JSON.stringify([staff.staff_id, guard(s), a, issue]);
  function close() {
    if (action) remember(reasonKey(action, hold), "");
    choose(undefined);
    write("");
    setDate("");
    setClass("");
    setHold("");
    say("");
  }
  async function send() {
    if (pending.current || !action) return;
    if (!unknown && action === "approve" && date <= today()) {
      say("Choose a future review date.");
      return;
    }
    pending.current = true;
    wait(true);
    lock(true);
    say("");
    let posted = false;
    try {
      const current = await api.detail(s.version_id);
      if (
        unknown ||
        JSON.stringify(guard(current.summary)) !== JSON.stringify(guard(s)) ||
        current.summary.serving_version_id !== s.serving_version_id ||
        current.approval_cycle !== card.approval_cycle ||
        (action === "lift_hold" && !openHolds(current).some((h) => h.hold_id === hold)) ||
        !allowed(current, staff).includes(action)
      ) {
        update(current);
        choose(undefined);
        say(
          unknown
            ? "Current record loaded. Check history before deciding again."
            : "This changed while you were reading. Review the new record.",
        );
        uncertain(false);
        return;
      }
      const move: Move = { expected: guard(s), action };
      if (needsReason) move.reason = reason.trim();
      if (needsClass) move.classification = classification as Move["classification"];
      if (action === "approve") move.review_date = date;
      if (action === "lift_hold") move.hold_id = hold;
      posted = true;
      const result = await api.detail(s.version_id, move);
      update(result);
      close();
      say("Decision recorded · " + states[result.summary.state] + " · " + result.saved_at);
    } catch (error) {
      if (error instanceof Failure && error.status === 409) {
        uncertain(true);
        say("This changed while you were reading. Reload before deciding again.");
      } else if (error instanceof Failure && error.status === 422) {
        say(error.issues.map(issueText).join(" ") || "The decision was refused.");
      } else if (error instanceof Failure && [400, 404, 413].includes(error.status)) {
        say("Decision unavailable. Check the record and your entries.");
      } else if (posted || unknown) {
        uncertain(true);
        say(
          "We couldn’t confirm the result. Use may continue. Check again and escalate urgent stops if unavailable.",
        );
      } else say("Couldn’t check this version. No decision sent.");
    } finally {
      pending.current = false;
      wait(false);
      lock(false);
    }
  }
  return (
    <section id="Decision">
      <h2 ref={heading} tabIndex={-1}>
        {action ? labels[action] : "Decision"}
      </h2>
      {message && (
        <Notice kind={message.startsWith("Decision recorded") ? "news" : "problem"}>{message}</Notice>
      )}
      {unknown ? (
        <Button busy={busy && "Checking…"} onClick={() => void send()}>
          Check again
        </Button>
      ) : action ? (
        <div
          className="paper"
          onKeyDown={(e) => {
            if (e.key === "Escape" && !busy) close();
          }}
        >
          <h3>
            {s.title} · Version {s.version} · Revision {s.revision}
          </h3>
          <p>{effect[action]}</p>
          {s.serving_version && <p>Current serving version · {s.serving_version}</p>}
          {action === "approve" && (
            <TextField
              label="Next review date (UTC)"
              type="date"
              value={date}
              disabled={busy}
              error={date && date <= today() ? "Choose a future date." : undefined}
              onChange={(e) => {
                setDate(e.target.value);
              }}
            />
          )}
          {action === "publish" && (
            <p>
              Approved by {card.approver_role?.replaceAll("_", " ")} · Review due {s.review_date}
            </p>
          )}
          {action === "lift_hold" && (
            <SelectField
              label="Concern to clear"
              value={hold}
              disabled={busy}
              onChange={(e) => {
                setHold(e.target.value);
                write(recall(reasonKey(action, e.target.value)));
              }}
            >
              <option value="">Choose one</option>
              {openHolds(card).map((h) => (
                <option key={h.hold_id} value={h.hold_id}>
                  {h.reason} · {h.placed_at}
                </option>
              ))}
            </SelectField>
          )}
          {needsClass && (
            <SelectField
              label="Reason class"
              value={classification}
              disabled={busy}
              onChange={(e) => {
                setClass(e.target.value);
              }}
            >
              <option value="">Choose one</option>
              {options.map((k) => (
                <option key={k} value={k}>
                  {classes[k as keyof typeof classes]}
                </option>
              ))}
            </SelectField>
          )}
          {action === "withdraw" && (
            <p>
              Replacement linking is unavailable. Withdrawal does not wait for classification confirmation.
            </p>
          )}
          {needsReason && (
            <TextField
              label="Reason"
              hint={action === "lift_hold" && !hold ? "Choose a concern first." : undefined}
              value={reason}
              required
              disabled={busy || (action === "lift_hold" && !hold)}
              maxLength={500}
              onChange={(e) => {
                write(e.target.value);
                remember(reasonKey(action, hold), e.target.value);
              }}
            />
          )}
          <div className="tools">
            <Button kind="other" disabled={busy} onClick={close}>
              Cancel
            </Button>
            <Button
              busy={busy && "Checking…"}
              disabled={
                (needsReason && !reason.trim()) ||
                (needsClass && !classification) ||
                (action === "approve" && date <= today()) ||
                (action === "lift_hold" && !hold)
              }
              onClick={() => void send()}
            >
              {labels[action]} for version {s.version}
            </Button>
          </div>
        </div>
      ) : (
        <div className="tools">
          {choices.map((a) => (
            <Button
              key={a}
              id={"choose-" + a}
              kind={a === "request_changes" ? "other" : "main"}
              onClick={(e) => {
                trigger.current = e.currentTarget.id;
                close();
                choose(a);
                const saved = recall(reasonKey(a));
                if (saved) {
                  write(saved);
                  say("Unsent reason restored. Check it before confirming.");
                }
              }}
            >
              {labels[a]}
            </Button>
          ))}
          {!choices.length && <p>No available decisions for this account.</p>}
        </div>
      )}
      {staff.roles.includes("author") && (
        <p className="hint">
          Rights stop unavailable here. Escalate a rights concern to the operator immediately. Only the
          founder can clear rights with written proof.
        </p>
      )}
      {s.state === "withdrawn" && (
        <p>Classification confirmation unavailable until the current proposal can be verified.</p>
      )}
    </section>
  );
}
