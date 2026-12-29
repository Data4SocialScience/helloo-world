import type { BrowserContext } from "@playwright/test";
import type { Schema, Move, Summary } from "../../src/staff/policy.ts";
import { examples, reviewer, uuid } from "./examples.ts";

// Per-browser synthetic server. Only the test runner installs these routes.
export async function practice(context: BrowserContext) {
  const cards = examples();
  let number = 1000;
  let quartzReads = 0;
  await context.route("**/api/admin/**", async (route) => {
    const request = route.request();
    const { pathname, searchParams: q } = new URL(request.url());
    const path = pathname.slice("/api/admin/".length);
    if (!request.headers().authorization) return route.fulfill({ status: 401 });
    if (path === "session") return route.fulfill({ json: reviewer });
    if (path === "cards") {
      const items = cards
        .map((c) => c.summary)
        .filter(
          (s) =>
            s.version === 2 &&
            (!q.has("state") || q.get("state") === s.state) &&
            (!q.has("age_band") || q.get("age_band") === "5-8") &&
            (!q.has("held") || q.get("held") === String(s.held)) &&
            (!q.has("placeholder") || q.get("placeholder") === String(s.placeholder)) &&
            (!q.has("content_class") || q.get("content_class") === String(s.content_class)) &&
            (!q.has("due_by") || (s.review_date && s.review_date <= (q.get("due_by") ?? ""))),
        );
      const start = Number(q.get("cursor"));
      const end = start + Number(q.get("limit"));
      return route.fulfill({
        json: {
          items: items.slice(start, end),
          next_cursor: end < items.length ? String(end) : null,
        } satisfies Schema["CardList"],
      });
    }
    const card = cards.find((c) => c.summary.version_id === path.split("/")[1]);
    if (!card) return route.fulfill({ status: 404 });
    if (request.method() === "GET") {
      // A predecessor stops serving between opening the card and confirming.
      if (card.summary.title === "Quartz" && card.summary.version === 2 && ++quartzReads === 2) {
        const previous = card.versions.find((v) => v.version === 1);
        if (previous) {
          previous.state = "withdrawn";
          previous.revision++;
        }
        for (const v of card.versions) {
          delete v.serving_version;
          delete v.serving_version_id;
        }
      }
      return route.fulfill({ json: card });
    }
    const move = request.postDataJSON() as Move;
    const { summary: s } = card;
    if (!path.endsWith("/transition") || request.method() !== "POST") return route.fulfill({ status: 400 });
    if (
      s.title === "Cloud" ||
      s.version_id !== move.expected.version_id ||
      s.revision !== move.expected.revision ||
      s.state !== move.expected.state ||
      s.hash !== move.expected.hash
    ) {
      s.revision++;
      return route.fulfill({ status: 409, json: { code: "stale_version" } });
    }
    const at = new Date().toISOString();
    const next: Partial<Record<Move["action"], Summary["state"]>> = {
      approve: "approved",
      request_changes: "draft",
      return_to_draft: "draft",
      withdraw: "withdrawn",
      publish: "published",
    };
    const before = s.state;
    if (move.action === "approve") {
      if (
        s.held ||
        s.synthetic ||
        s.placeholder ||
        card.contributors.includes(reviewer.staff_id) ||
        !move.review_date ||
        card.issues.length
      )
        return route.fulfill({
          status: 422,
          json: { issues: [{ code: "incomplete_metadata", pointer: "/summary" }] },
        });
      card.approved_at = at;
      card.approved_by = reviewer.staff_id;
      card.approver_role = "clinical_reviewer";
      s.review_date = move.review_date;
    }
    if (move.action === "return_to_draft") {
      delete card.approved_by;
      delete card.approved_at;
      delete card.approver_role;
      delete s.review_date;
    }
    if (move.action === "hold" || move.action === "lift_hold") {
      const holds = card.holds;
      if (move.action === "hold")
        holds.push({
          hold_id: uuid(number++),
          origin: "clinician",
          scope: "all",
          versions: [],
          reason: move.reason ?? "",
          placed_by: reviewer.staff_id,
          placed_at: at,
        });
      else {
        const hold = holds.find((h) => h.hold_id === move.hold_id);
        if (!hold || hold.lifted_at) return route.fulfill({ status: 409 });
        hold.lifted_at = at;
        hold.lifted_by = reviewer.staff_id;
        hold.resolution = move.reason;
      }
      for (const other of cards.filter((c) => c.summary.card_id === s.card_id)) {
        other.holds = holds;
        other.summary.held = holds.some((h) => !h.lifted_at);
        if (other !== card) other.summary.revision++;
      }
    }
    s.state = next[move.action] ?? before;
    s.revision++;
    const serving = card.versions.find((v) => v.state === "published" && !v.held);
    for (const v of card.versions) {
      v.serving_version = serving?.version;
      v.serving_version_id = serving?.version_id;
    }
    card.saved_at = at;
    card.history.push({
      event_id: uuid(number++),
      actor: "staff",
      staff_id: reviewer.staff_id,
      at,
      action: move.action,
      reason: move.reason,
      before,
      after: s.state,
      revision: s.revision,
      hash: s.hash,
      classification: move.classification,
    });
    if (s.title === "Coral") return route.abort("connectionfailed");
    return route.fulfill({ json: card });
  });
}
