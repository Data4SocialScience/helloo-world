/** Longer than any answer should take, and shorter than a parent will wait. */
const LIMIT_MS = 20_000;

/**
 * `fetch`, given up after a set time. A stalled connection would otherwise
 * leave the parent with "Still trying…" until the browser gave up. It fails as
 * being offline does, and it covers reading the answer too.
 */
export function fetchInTime(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  const limit = new AbortController();
  setTimeout(() => {
    limit.abort();
  }, LIMIT_MS);
  const signals = [limit.signal, init?.signal].filter((one) => one instanceof AbortSignal);
  return fetch(input, { ...init, signal: signals.length > 1 ? AbortSignal.any(signals) : limit.signal });
}
