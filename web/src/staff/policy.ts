import type { components } from "../api/contract.generated";

export type Schema = components["schemas"];
export type Detail = Schema["CardDetail"];
export type Staff = Schema["StaffSession"];
export type Summary = Schema["CardSummary"];
export type Move = Schema["CardMove"];

export const states = {
  draft: "Draft",
  in_review: "In review",
  approved: "Approved",
  published: "Published",
  withdrawn: "Withdrawn",
};
export const labels = {
  approve: "Approve",
  request_changes: "Request changes",
  return_to_draft: "Return to draft",
  publish: "Publish",
  withdraw: "Withdraw",
  hold: "Place hold",
  lift_hold: "Clear concern",
  classify: "Classify withdrawal",
  confirm_class: "Confirm classification",
};
export type Action = keyof typeof labels;
export const classes = {
  superseded_minor: "Minor replacement",
  superseded_material: "Material replacement",
  safety: "Safety",
  evidence: "Evidence",
  error: "Error",
  expired_unclassified: "Expiry awaiting classification",
  expired_material: "Expiry with material change",
  expired_no_change: "Expiry without change",
};

export function guard({ version_id, state, revision, hash }: Schema["VersionGuard"]) {
  return { version_id, state, revision, hash };
}
export function today() {
  return new Date().toISOString().slice(0, 10);
}
export const openHolds = (card: Detail) => card.holds.filter((h) => !h.lifted_at);
export function restricted(card: Detail) {
  return (
    card.summary.held ||
    openHolds(card).some((h) => h.scope === "all" || h.versions.includes(card.summary.version_id))
  );
}

// An incomplete read must not present an apparently complete review.
export function missingLinks(card: Detail) {
  const hasSource = (link: Schema["EvidenceLink"]) =>
    !!link.passage.trim() &&
    !!link.location.trim() &&
    card.sources.some((s) => s.source_version_id === link.source_version_id);
  return (
    !card.fields.claims.length ||
    card.fields.claims.some((c) =>
      c.uses_disclosure
        ? card.fields.content_class !== 3 || !card.fields.disclosure?.trim() || !!c.evidence
        : !c.evidence || !hasSource(c.evidence),
    ) ||
    (card.fields.situation_version_id && card.situation?.version_id !== card.fields.situation_version_id) ||
    card.situation?.evidence.some((e) => !hasSource(e)) ||
    card.fields.conditions.some(
      (c) =>
        !card.questions.some(
          (q) =>
            q.summary.version_id === c.question_version_id &&
            q.fields.fact?.fact_version_id === c.fact_version_id &&
            q.fields.wording &&
            q.fields.options?.length,
        ),
    )
  );
}

// DECISION_PENDING: D15 independent approval. D43 manual clinical holds only.
// The API remains authoritative, including earlier contributors on this card.
export function liftable(card: Detail) {
  return openHolds(card).filter(
    (h) =>
      h.origin !== "rights" &&
      (h.scope === "all" || h.versions.includes(card.summary.version_id)) &&
      !card.blocks.some((b) => b.action === "lift_hold" && b.hold_id === h.hold_id),
  );
}
export function latestClass(card: Detail) {
  return card.history.find((event) => event.event_id === card.latest_decision_id)?.classification;
}
export function allowed(card: Detail, staff: Staff): Action[] {
  const s = card.summary;
  const clinical = staff.roles.includes("clinical_reviewer");
  const review = clinical || staff.roles.includes("reviewer");
  const match = clinical && staff.review_classes.includes(s.content_class);
  const publisher = staff.roles.includes("publisher");
  const own = card.contributors.includes(staff.staff_id);
  const clean =
    !missingLinks(card) && !restricted(card) && !s.placeholder && !s.synthetic && !card.issues.length;
  const choices: Action[] = [];
  if (clinical) {
    choices.push("hold");
    if (!own && liftable(card).length) choices.push("lift_hold");
  }
  if (s.state === "in_review" && match) {
    choices.push("request_changes");
    if (clean && !own) choices.push("approve");
  }
  if (s.state === "approved") {
    if (match || publisher) choices.push("return_to_draft");
    // Replacement confirmation needs an authoritative proposal and predecessor.
    if (
      publisher &&
      clean &&
      s.review_date &&
      s.review_date > today() &&
      card.approved_at &&
      card.approved_by &&
      !card.contributors.includes(card.approved_by) &&
      card.approver_role === "clinical_reviewer" &&
      (s.published
        ? s.published.state === "published" &&
          !!card.proposed_class &&
          (!s.serving_version_id || s.serving_version_id === s.published.version_id) &&
          card.versions.some(
            (v) =>
              v.state === "published" && JSON.stringify(guard(v)) === JSON.stringify(guard(s.published ?? v)),
          )
        : !s.serving_version_id && !card.versions.some((v) => v.state === "published"))
    )
      choices.push("publish");
  }
  if ((review || publisher) && s.state === "published") choices.push("withdraw");
  const category = latestClass(card);
  if (
    s.state === "withdrawn" &&
    category &&
    card.confirmed === false &&
    !category.startsWith("expired_") &&
    (["safety", "evidence"].includes(category) ? match : publisher)
  )
    choices.push("confirm_class");
  if (review && s.state === "withdrawn") choices.push("classify");
  return choices.filter((a) => card.actions.includes(a));
}

export function issueText(issue: Schema["StaffIssue"], card?: Detail) {
  const messages: Record<string, string> = {
    wrong_state: "This action isn’t available at the current stage. Refresh the card to see what you can do.",
    invalid_input: "Check the selected values and required fields.",
    invalid_binding: "Choose a question that matches this fact.",
    general_caution_required: "Link a general caution to this exclusion.",
    duplicate: "Remove the duplicate entry.",
    replacement_unavailable: "Select a usable replacement.",
    wrong_hold: "Reload and select an open clinical concern.",
    copy_mismatch: "Reload the published version before copying.",
    contributor: "Another reviewer must approve this work.",
    prior_contributor: "A reviewer who has never contributed must clear this.",
    in_use: "Already in use. Prepare a successor.",
    dependency: "Check linked versions and their approvals.",
    placeholder: "Placeholder material cannot be approved.",
    synthetic: "Synthetic material cannot be approved.",
    overdue: "Choose a future review date.",
    unavailable: "This operation is unavailable.",
    role: "This action requires another staff role.",
    review_class: "This class needs an assigned reviewer.",
    predecessor: "Check the version being replaced.",
    clinical_class: "A clinical finding cannot be downgraded.",
    approver_invalid: "A new independent review is required.",
    rights_blocked: "Permission for this use hasn’t been confirmed.",
    missing_evidence: "A statement needs supporting evidence.",
    question_link: "A reviewed question needs linking.",
    unresolved_hold: "A clinical concern remains open.",
    incomplete_metadata: "Review information is incomplete.",
    index_unavailable: "Search preparation failed. Publication could not finish.",
  };
  const situation = /\/situation\/evidence\/(\d+)/.exec(issue.pointer)?.[1];
  if (situation !== undefined) {
    const link = card?.situation?.evidence[Number(situation)];
    const citation = card?.sources.find((s) => s.source_version_id === link?.source_version_id)?.citation;
    return (
      "Situation · " +
      (citation ?? "Source " + String(Number(situation) + 1)) +
      " · " +
      (messages[issue.code] ?? "An unresolved check needs attention.")
    );
  }
  const number = /\/claims\/(\d+)/.exec(issue.pointer)?.[1];
  return (
    (number ? "Statement at position " + String(Number(number) + 1) + " · " : "") +
    (messages[issue.code] ?? "An unresolved check needs attention.")
  );
}
