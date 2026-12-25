/** Why this register may not be built in this mode; empty when it may. */
type BuildProblems = (register: unknown, mode: string, now: Date) => Promise<string[]>;

// Stub: finds nothing yet.
export const buildProblems: BuildProblems = () => Promise.resolve([]);
