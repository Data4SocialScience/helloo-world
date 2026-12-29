import { describe, expect, it, vi } from "vitest";
import { getHealth, HealthContractError } from "./health";

// Contract: api/openapi.yaml, GET /api/health (operationId getHealth).
// 200 with body {"status": "ok"} and no other properties.
function stubFetch(status: number, body: unknown, contentType = "application/json") {
  const fetchMock = vi.fn<typeof fetch>(() =>
    Promise.resolve(
      new Response(typeof body === "string" ? body : JSON.stringify(body), {
        status,
        headers: { "Content-Type": contentType, "Cache-Control": "no-store" },
      }),
    ),
  );
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

describe("getHealth (contract: GET /api/health)", () => {
  it("requests GET /api/health without caching and returns the contract body", async () => {
    const fetchMock = stubFetch(200, { status: "ok" });

    await expect(getHealth()).resolves.toEqual({ status: "ok" });

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0] ?? [];
    expect(url).toBe("/api/health");
    expect(init?.method).toBe("GET");
    expect(init?.cache).toBe("no-store");
  });

  it("rejects a non-200 response: the contract defines no error response", async () => {
    stubFetch(503, { status: "ok" });
    await expect(getHealth()).rejects.toBeInstanceOf(HealthContractError);
  });

  it.each([
    ["a different status value", { status: "degraded" }],
    ["a missing status", {}],
    ["an extra property (additionalProperties: false)", { status: "ok", version: "1" }],
    ["a non-object body", ["ok"]],
    ["a null body", null],
  ])("rejects %s", async (_label, body) => {
    stubFetch(200, body);
    await expect(getHealth()).rejects.toBeInstanceOf(HealthContractError);
  });

  it("rejects a body that is not JSON", async () => {
    stubFetch(200, "ok", "text/plain");
    await expect(getHealth()).rejects.toBeInstanceOf(HealthContractError);
  });

  it("rejects a valid body served as text/plain: the contract's media type is application/json", async () => {
    stubFetch(200, { status: "ok" }, "text/plain");
    await expect(getHealth()).rejects.toBeInstanceOf(HealthContractError);
  });

  it("rejects a response with no Content-Type", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn<typeof fetch>(() => {
        const response = new Response(JSON.stringify({ status: "ok" }), { status: 200 });
        response.headers.delete("Content-Type");
        return Promise.resolve(response);
      }),
    );
    await expect(getHealth()).rejects.toBeInstanceOf(HealthContractError);
  });

  it("accepts application/json with a charset parameter", async () => {
    stubFetch(200, { status: "ok" }, "application/json; charset=utf-8");
    await expect(getHealth()).resolves.toEqual({ status: "ok" });
  });

  // Runs after the tests above (Vitest runs a file's tests in order): a fetch
  // stub from an earlier test must not leak into a later one.
  it("starts each test with the real fetch, not an earlier test's stub", () => {
    expect(vi.isMockFunction(globalThis.fetch)).toBe(false);
  });
});
