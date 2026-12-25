import { useState } from "react";
import type { Answer, Refusal } from "../api/api";
import { DRAFT } from "../copy/words";

/**
 * Runs one save at a time. Nothing counts as saved until the server says so
 * (SR-04). `run` gives the saved data, the server's refusal, or null when the
 * save failed; then `problem` already says so.
 */
export function useSave() {
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  async function run<T>(
    save: () => Promise<Answer<T>>,
  ): Promise<{ saved: T } | { refusal: Refusal } | null> {
    setBusy(true);
    setProblem(null);
    const answer = await save();
    setBusy(false);
    if (answer.ok) {
      return { saved: answer.data };
    }
    if (answer.why === "refused") {
      return { refusal: answer.refusal };
    }
    setProblem(DRAFT.notSaved);
    return null;
  }

  return { busy, problem, setProblem, run };
}
