import { useRef, useState } from "react";
import { Button, TextField } from "../ui/controls";
import { pages } from "./catalog";
import type { Detail, Schema } from "./policy";
import { recall, remember } from "./unsent";
import { refusal, unknownResult, type Context } from "./writing";

type Props = Context & { card: Detail; lock: (v: boolean) => void; update: (v: Detail) => void };
export function Rights({ card, api, staff, lock, update }: Props) {
  const [target, pick] = useState("");
  const selected = useRef("");
  const [reason, write] = useState("");
  const [busy, wait] = useState(false);
  const [message, say] = useState("");
  const [unknown, check] = useState(false);
  const [uses, show] = useState<Schema["SourceUses"]["items"]>();
  const id = card.summary.version_id;
  const source = card.sources.find((s) => s.source_version_id === target);
  if (
    !staff.roles.includes("author") ||
    !card.actions.some((a) => a === "stop_card_rights" || a === "restrict_source")
  )
    return null;
  function choose(value: string) {
    selected.current = value;
    pick(value);
    write(recall("rights/" + id + value));
    say("");
    check(false);
    show(undefined);
    if (value && value !== "card")
      void pages<Schema["SourceUses"]["items"][number]>(api, "sources/" + value + "/uses").then(
        (rows) => {
          if (selected.current === value) show(rows);
        },
        () => {
          if (selected.current === value) say("Impact list unavailable. You can still stop use.");
        },
      );
  }
  async function send() {
    if (busy || !target || !reason.trim()) return;
    wait(true);
    lock(true);
    let confirmed = false;
    try {
      if (!unknown) {
        if (source) {
          const result = await api.write<Schema["RightsStatus"]>(
            "sources/" + source.source_version_id + "/restrictions",
            { expected_rights_revision: source.current.rights_revision, reason: reason.trim() },
            staff,
          );
          if (result.source_version_id !== target || result.state !== "restricted") throw Error();
        } else if (target === "card") {
          const hold = await api.write<Schema["HoldRecord"]>(
            "cards/" + id + "/rights-stops",
            { reason: reason.trim() },
            staff,
          );
          if (hold.origin !== "rights" || !hold.versions.includes(id) || hold.lifted_at) throw Error();
        } else throw Error();
        confirmed = true;
        remember("rights/" + id + target, "");
      }
      const current = await api.detail(id);
      update(current);
      api.checkedHistory();
      pick("");
      check(false);
      say(
        confirmed
          ? "Rights stop recorded."
          : "Current record loaded. Verify restrictions and escalate if absent. Use may continue.",
      );
    } catch (e) {
      if (confirmed) {
        say("Stop recorded. Reload to see current restrictions.");
        check(true);
      } else if (!unknown && refusal(e))
        say(refusal(e) + " Use may continue. Alert the authorised operator immediately.");
      else {
        check(true);
        say(unknownResult + " Use may continue. Alert the authorised operator immediately.");
      }
    } finally {
      wait(false);
      lock(false);
    }
  }
  return (
    <section className="paper">
      <h2>Rights concern</h2>
      <p>Only the founder can clear rights with written proof.</p>
      {!target ? (
        <div className="tools">
          {card.actions.includes("stop_card_rights") && (
            <Button
              kind="other"
              onClick={() => {
                choose("card");
              }}
            >
              Stop this entire card
            </Button>
          )}
          {card.actions.includes("restrict_source") &&
            card.sources.map((s) => (
              <Button
                kind="other"
                key={s.source_version_id}
                onClick={() => {
                  choose(s.source_version_id);
                }}
              >
                Restrict source · {s.citation}
              </Button>
            ))}
        </div>
      ) : (
        <>
          <p>
            {source
              ? "Stop every use of this source · " + source.citation + " · " + source.current.state
              : "Stop all versions, including future versions, of " + card.summary.title}
          </p>
          {uses?.map((u) => (
            <p key={u.version_id}>
              {u.version_id} · {u.state} · {u.via_situation ? "Situation" : ""} · Statements{" "}
              {u.claim_numbers.join(", ")}
            </p>
          ))}
          <TextField
            label="Rights concern reason"
            disabled={busy || unknown}
            maxLength={500}
            value={reason}
            onChange={(e) => {
              write(e.target.value);
              remember("rights/" + id + target, e.target.value);
            }}
          />
          {!unknown && (
            <Button
              kind="other"
              disabled={busy}
              onClick={() => {
                choose("");
              }}
            >
              Cancel
            </Button>
          )}
          <Button disabled={busy || !reason.trim()} onClick={() => void send()}>
            {unknown ? "Check restrictions" : "Confirm immediate rights stop"}
          </Button>
        </>
      )}
      <p role="status">{message}</p>
    </section>
  );
}
