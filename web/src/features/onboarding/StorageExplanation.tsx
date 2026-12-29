import type { Consent } from "../../api/api";
import { WORDS } from "../../copy/words";

const UNITS = { D: "day", W: "week", M: "month", Y: "year" } as const;

/** "P12M" as "12 months". Anything less simple is shown as it is, not guessed. */
export function periodInWords(period: string): string {
  const [, count, unit] = /^P(\d+)([DWMY])$/.exec(period) ?? [];
  if (count === undefined || unit === undefined) {
    return period;
  }
  return `${count} ${UNITS[unit as keyof typeof UNITS]}${count === "1" ? "" : "s"}`;
}

/**
 * What is kept with saving on or off (F01-S03, F06-S02). Sign-up, Settings and
 * the turn-off confirmation all use this one component, so the words always
 * match. DECISION_PENDING: D02, D06, D10 and D40; the words are the server's.
 */
export function StorageExplanation({ wording, on }: { wording: Consent["storage_wording"]; on: boolean }) {
  return (
    <>
      <ul>
        {(on ? wording.on : wording.off).map((line) => (
          <li key={line}>{line}</li>
        ))}
      </ul>
      {on && (
        <p className="period">
          {WORDS.messagesKeptFor} <strong>{periodInWords(wording.raw_text_period)}</strong>
        </p>
      )}
    </>
  );
}
