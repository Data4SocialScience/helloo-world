import type { Detail, Staff, Summary, Schema } from "../../src/staff/policy.ts";

// Synthetic HTTP responses only. Unflagged rows simulate eligible wire shapes.
// They are never exported to a content store or served by the web build.
export const reviewer: Staff = {
  staff_id: uuid(901),
  roles: ["author", "clinical_reviewer", "publisher"],
  review_classes: [3],
};
export function uuid(n: number) {
  return "00000000-0000-4000-8000-" + String(n).padStart(12, "0");
}
const time = "2026-12-01T09:00:00Z";
const marker = "[REVIEWER_COPY: PENDING]";
export function examples(): Detail[] {
  const result: Detail[] = [];
  const names = [
    "Amber",
    "Indigo",
    "Cedar",
    "Linen",
    "Moss",
    "Violet",
    "Copper",
    "Slate",
    "Cloud",
    "Coral",
    "Pearl",
    "Fern",
    "Quartz",
  ];
  names.forEach((title, i) => {
    const previous = title === "Pearl" || title === "Quartz";
    const state: Summary["state"] =
      title === "Slate"
        ? "published"
        : title === "Copper" || title === "Pearl"
          ? "approved"
          : title === "Fern"
            ? "draft"
            : "in_review";
    const held = title === "Cedar";
    const current: Summary = {
      version_id: uuid(2 * i + 2),
      latest_version_id: uuid(2 * i + 2),
      latest_version: 2,
      revision: 1,
      version: 2,
      hash: "b".repeat(64),
      state,
      card_id: uuid(i + 100),
      title,
      content_class: 3,
      placeholder: title === "Fern",
      synthetic: title === "Fern",
      held,
      review_date: state === "approved" || state === "published" ? "2099-01-01" : undefined,
      serving_version: previous ? 1 : state === "published" ? 2 : undefined,
      serving_version_id: previous ? uuid(2 * i + 1) : state === "published" ? uuid(2 * i + 2) : undefined,
    };
    const old: Summary = {
      ...current,
      version: 1,
      version_id: uuid(2 * i + 1),
      state: previous ? "published" : "withdrawn",
      hash: "a".repeat(64),
      review_date: "2098-01-01",
    };
    const source = uuid(401);
    const evidence = { source_version_id: source, passage: "[Practice passage A]", location: "Section 2" };
    const fact = uuid(500);
    const question = uuid(501);
    const shared: Schema["ReviewDetail"] = {
      summary: {
        version_id: question,
        asset_id: uuid(502),
        version: 1,
        revision: 1,
        hash: "d".repeat(64),
        kind: "question",
        key: "Practice",
        state: "approved",
        required_role: "clinical_reviewer",
        placeholder: false,
        synthetic: false,
        review_date: "2099-01-01",
      },
      fields: {
        key: "Practice",
        category: "clinical",
        wording: marker,
        fact: { fact_version_id: fact, key: "Example", definition: marker, value_type: "code" },
        options: [
          { code: "one", label: "[Option A]", value: "one" },
          { code: "unknown", label: "Unknown", value: "unknown" },
        ],
      },
      dependent_versions: [uuid(2), uuid(8)],
      actions: [],
      blocks: [],
      saved_at: time,
      issues: [],
      history: [],
      contributors: [],
      versions: [],
    };
    for (const summary of [current, old]) {
      const long = title === "Linen";
      const claims: Schema["CardClaim"][] = Array.from({ length: long ? 10 : 2 }, (_, n) => ({
        number: n + 1,
        kind: n % 2 ? "explanation" : "action",
        locked: n % 2 === 0,
        variant: n > 5 ? "no_cost" : "general",
        wording: (summary.version === 1 ? "Earlier wording " : "") + marker + " " + String(n + 1),
        uses_disclosure: false,
        evidence,
      }));
      const approved = summary.state === "approved" || summary.state === "published";
      const detail: Detail = {
        summary,
        approval_cycle: 1,
        blocks: [],
        versions: [old, current],
        fields: {
          title,
          content_class: 3,
          age_min_months: 60,
          age_max_months: 107,
          events: ["Example"],
          facets: [],
          contexts: [],
          exclusions: [],
          red_flags: [],
          techniques: [],
          claims,
          conditions: held
            ? []
            : [
                {
                  number: 1,
                  kind: "applicability",
                  fact_version_id: fact,
                  question_version_id: question,
                  operator: "eq",
                  value: "one",
                  plain_words: marker,
                  exclusion: false,
                },
              ],
          variants: long
            ? [
                { variant: "general", conditions: [] },
                { variant: "no_cost", conditions: [1] },
              ]
            : [{ variant: "general", conditions: [] }],
          adaptations: [],
          examples: ["[Example phrase]"],
          incompatible_cards: [],
          disclosure: marker,
        },
        sources: [
          {
            source_version_id: source,
            source_key: "A",
            current: {
              source_version_id: source,
              rights_revision: uuid(403),
              state: "cleared",
              permitted_uses: ["Review"],
            },
            evidence_pointers: claims.map((_, index) => "/fields/claims/" + String(index) + "/evidence"),
            citation: "Practice reference A",
            url: "https://example.invalid",
            population: "Population A",
            limitations: "[Limitation] ".repeat(long ? 42 : 1),
            licence: "Practice only",
            rights_revision: uuid(403),
            flag: "Practice",
            permitted_uses: ["Review"],
          },
        ],
        situation: {
          version_id: uuid(404),
          external_id: "Practice",
          description: "[Example situation]",
          risk: marker,
          evidence: title === "Moss" ? [{ ...evidence, source_version_id: uuid(405) }] : [],
        },
        questions: held ? [] : [shared],
        holds: held
          ? [1, 2].map((n) => ({
              hold_id: uuid(600 + n),
              origin: "import",
              scope: "all",
              versions: [],
              reason: "[Concern " + String(n) + "]",
              placed_by: uuid(903),
              placed_at: time,
            }))
          : [],
        actions: [
          "approve",
          "request_changes",
          "hold",
          "lift_hold",
          "withdraw",
          "publish",
          "return_to_draft",
          "classify",
        ],
        issues: title === "Moss" ? [{ code: "rights_blocked", pointer: "/situation/evidence/0" }] : [],
        history:
          title === "Violet"
            ? [
                {
                  action: "request_changes",
                  actor: "staff",
                  staff_id: uuid(902),
                  event_id: uuid(800),
                  reason: "[Earlier correction]",
                  before: "in_review",
                  after: "draft",
                  at: time,
                  revision: 1,
                  hash: summary.hash,
                },
              ]
            : [],
        contributors: [title === "Indigo" ? reviewer.staff_id : uuid(903)],
        saved_at: time,
        ...(approved
          ? { approved_by: uuid(902), approved_at: time, approver_role: "clinical_reviewer" }
          : {}),
      };
      const first = detail.sources[0];
      if (title === "Moss" && first)
        detail.sources.push({
          ...first,
          source_version_id: uuid(405),
          source_key: "B",
          current: {
            source_version_id: uuid(405),
            rights_revision: uuid(406),
            state: "restricted",
            permitted_uses: [],
          },
          rights_revision: uuid(406),
          evidence_pointers: ["/situation/evidence/0"],
          citation: "Situation reference B",
          flag: "Restricted",
          permitted_uses: [],
        });
      result.push(detail);
    }
  });
  return result;
}
