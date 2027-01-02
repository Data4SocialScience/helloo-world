import type { SignIn } from "../sign-in/sign-in";
import { fetchInTime } from "../api/time-limit";
import type { Detail, Move, Schema, Staff } from "./policy";

export class Failure extends Error {
  reused = false;
  status: number;
  issues: Schema["StaffIssue"][];
  constructor(status = 0, issues: Schema["StaffIssue"][] = []) {
    super("Staff request failed");
    this.status = status;
    this.issues = issues;
  }
}
export class AccessInterrupted extends Error {
  readonly suspended: boolean;
  constructor(suspended: boolean) {
    super("Access interrupted");
    this.suspended = suspended;
  }
}

export function staffApi(
  auth: SignIn,
  subject: string,
  signal: AbortSignal,
  leave: (status: number) => void,
  permitted: () => Staff | undefined,
) {
  // Scoped to this login. No decision data survives a refusal.
  let unconfirmed = false;
  async function request<T>(path: string, move?: object, reviewedAs?: Staff, method = "POST"): Promise<T> {
    if (path.split("?")[0]?.includes("..") || path.includes("\\")) throw new Failure(400);
    const pass = await auth.passFor(subject);
    signal.throwIfAborted();
    if (pass.state !== "ready") {
      if (pass.state !== "unavailable") leave(401);
      throw new Failure();
    }
    // Recheck after token acquisition. A suspended tab may have lost this role.
    if (move) {
      const active = permitted();
      if (!reviewedAs || reviewedAs !== active) throw new AccessInterrupted(!active);
      unconfirmed = true;
    }
    const response = await fetchInTime("/api/admin/" + path, {
      signal,
      cache: "no-store",
      redirect: "error",
      credentials: "omit",
      headers: { Authorization: "Bearer " + pass.token, ...(move && { "Content-Type": "application/json" }) },
      method: move ? method : "GET",
      body: move ? JSON.stringify(move) : undefined,
    });
    signal.throwIfAborted();
    if (response.status === 401 || response.status === 403) leave(response.status);
    if (move && [400, 404, 409, 413, 422].includes(response.status)) unconfirmed = false;
    if (response.status === 409) {
      const failure = new Failure(409);
      const error = (await response.json().catch(() => null)) as { reason?: string } | null;
      failure.reused = error?.reason === "id_reused";
      throw failure;
    }
    if (response.status === 422) {
      const data = (await response.json()) as Schema["StaffIssues"];
      throw new Failure(422, data.issues);
    }
    if (response.status !== 200) throw new Failure(response.status);
    const data = (await response.json()) as T;
    signal.throwIfAborted();
    if (!data) throw new Failure();
    return data;
  }
  async function detail(id: string, ...decision: [] | [Move, Staff]) {
    const [move, reviewedAs] = decision;
    if (!/^[a-f0-9-]{36}$/i.test(id)) throw new Failure(404);
    const data = await request<Detail>("cards/" + id + (move ? "/transition" : ""), move, reviewedAs);
    if (
      data.summary.version_id !== id ||
      typeof data.fields !== "object" ||
      !Array.isArray(data.actions) ||
      !Array.isArray(data.history) ||
      !Number.isSafeInteger(data.summary.revision) ||
      !/^[0-9a-f]{64}$/.test(data.summary.hash) ||
      (move && data.summary.revision <= move.expected.revision)
    )
      throw new Failure();
    if (move) unconfirmed = false;
    return data;
  }
  return {
    read: <T>(path: string) => request<T>(path),
    write: <T>(path: string, data: object, staff: Staff, method = "POST") =>
      request<T>(path, data, staff, method),
    unconfirmed: () => unconfirmed,
    checkedHistory: () => {
      unconfirmed = false;
    },
    session: () => request<Staff>("session"),
    list: (filters: URLSearchParams) => request<Schema["CardList"]>("cards?" + filters.toString()),
    detail,
  };
}
export type Api = ReturnType<typeof staffApi>;
