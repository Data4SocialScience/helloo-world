import { useEffect, useState } from "react";
import { Button, TextField } from "../ui/controls";
import { pages } from "./catalog";
import type { Schema } from "./policy";
import { effective, refusal, same, unknownResult, uuidPattern, type Context } from "./writing";
import { recall, remember } from "./unsent";

type Entry = Schema["AccessEntry"];
type Target = Schema["AccessTarget"];
export function Access({ api, staff, lock }: Context & { lock: (busy: boolean) => void }) {
  const [rows, show] = useState<Entry[]>();
  const [error, fail] = useState(false);
  const [turn, retry] = useState(0);
  const [target, select] = useState<Target>({ scope: "global" });
  const [message, say] = useState("");
  const [confirmation, confirm] = useState(false);
  const [busy, wait] = useState(false);
  const [reason, write] = useState(() => recall("access"));
  useEffect(() => {
    let active = true;
    void pages<Entry>(api, "draft-access").then(
      (data) => {
        if (!active) return;
        if (
          !data.some((r) => r.target.scope === "global") ||
          data.some(
            (r) => !Number.isSafeInteger(r.sequence) || r.sequence < 0 || typeof r.enabled !== "boolean",
          )
        ) {
          fail(true);
          return;
        }
        show(data);
      },
      () => {
        if (active) fail(true);
      },
    );
    return () => {
      active = false;
    };
  }, [api, turn]);
  function refresh() {
    show(undefined);
    fail(false);
    retry(turn + 1);
    confirm(false);
  }
  if (!staff.roles.includes("publisher")) return null;
  const row = rows?.find((r) => same(r.target, target));
  const valid = target.scope === "global" || uuidPattern.test(target.version_id ?? "");
  async function send() {
    if (!rows || !valid || !confirmation || busy || !reason.trim()) return;
    wait(true);
    lock(true);
    const change: Schema["AccessChange"] = {
      target,
      enabled: !row?.enabled,
      reason: reason.trim(),
      expected_sequence: row?.sequence ?? 0,
    };
    try {
      const result = await api.write<Entry>("draft-access", change, staff);
      if (
        !same(result.target, target) ||
        result.enabled !== change.enabled ||
        !Number.isSafeInteger(result.sequence) ||
        result.sequence <= change.expected_sequence
      )
        throw Error();
      api.checkedHistory();
      say("Setting recorded. Check effective access below.");
      write("");
      remember("access", "");
    } catch (e) {
      say(refusal(e) || unknownResult);
    } finally {
      refresh();
      wait(false);
      lock(false);
    }
  }
  return (
    <section className="author">
      <h1>Internal draft tests</h1>
      <p>
        For internal testing only. This never publishes a card or overrides safety or rights. Global access OR
        an exact exception enables the setting. Both default off. Turning one off can leave access on.
      </p>
      <p role="status">{message}</p>
      {error ? (
        <p>Access unknown. Couldn’t read all settings.</p>
      ) : !rows ? (
        <p>Reading all settings…</p>
      ) : (
        <>
          <fieldset disabled={busy || confirmation}>
            <legend>Choose one setting</legend>
            <label>
              Scope
              <select
                value={target.scope}
                onChange={(e) => {
                  select({ scope: e.target.value as Target["scope"] });
                }}
              >
                <option value="global">Global</option>
                <option value="card">Card</option>
                <option value="question">Question</option>
              </select>
            </label>
            {target.scope !== "global" && (
              <TextField
                label="Exact version ID"
                value={target.version_id ?? ""}
                onChange={(e) => {
                  select({ ...target, version_id: e.target.value });
                }}
              />
            )}
            <TextField
              maxLength={500}
              label="Reason for changing access"
              value={reason}
              onChange={(e) => {
                write(e.target.value);
                remember("access", e.target.value);
              }}
            />
          </fieldset>
          {valid && (
            <p>
              Selected setting · {row?.enabled ? "On" : "Off"} · Sequence {row?.sequence ?? 0} · Effective for
              this scope · {effective(rows, target) ? "On" : "Off"}
            </p>
          )}
          {confirmation ? (
            <article>
              <h2>
                {row?.enabled ? "Disable" : "Enable"} {target.scope} · {target.version_id ?? "all items"}
              </h2>
              <Button
                disabled={busy}
                onClick={() => {
                  confirm(false);
                }}
              >
                Cancel
              </Button>
              <Button disabled={busy} onClick={() => void send()}>
                Confirm setting
              </Button>
            </article>
          ) : (
            <Button
              disabled={!valid || !reason.trim()}
              onClick={() => {
                confirm(true);
              }}
            >
              Review setting change
            </Button>
          )}
          <h2>Recorded settings</h2>
          {rows.map((r) => (
            <article key={JSON.stringify(r.target)}>
              <p>
                {r.target.scope} {r.target.version_id} · {r.enabled ? "On" : "Off"} · Sequence {r.sequence}
              </p>
              <p>
                {r.changed_at ?? "Default"} · {r.changed_by} · {r.reason}
              </p>
            </article>
          ))}
        </>
      )}
      <Button disabled={busy} onClick={refresh}>
        Reload settings
      </Button>
    </section>
  );
}
