// Hand-written client for the one operation in api/openapi.yaml (T1).
// Generating types from the contract (openapi-typescript) is not approved
// for T1 (docs/proposals/T1.md section 3.2); it would be proposed at T3.

/** components.schemas.Health: exactly {"status": "ok"}. */
export interface Health {
  status: "ok";
}

/** The response did not match the contract for GET /health. */
export class HealthContractError extends Error {
  constructor(reason: string) {
    super(`GET /health did not match the contract: ${reason}`);
    this.name = "HealthContractError";
  }
}

function isHealth(body: unknown): body is Health {
  if (typeof body !== "object" || body === null || Array.isArray(body)) {
    return false;
  }
  const keys = Object.keys(body);
  return keys.length === 1 && keys[0] === "status" && (body as { status: unknown }).status === "ok";
}

/** operationId getHealth. Same-origin request; the contract sets no auth. */
export async function getHealth(): Promise<Health> {
  const response = await fetch("/health", { method: "GET", cache: "no-store" });
  if (response.status !== 200) {
    throw new HealthContractError(`status ${String(response.status)}`);
  }
  let body: unknown;
  try {
    body = await response.json();
  } catch {
    throw new HealthContractError("body is not JSON");
  }
  if (!isHealth(body)) {
    throw new HealthContractError("body is not the Health schema");
  }
  return body;
}
