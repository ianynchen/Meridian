/**
 * PLACEHOLDER for the client generated from `meridian-router`'s OpenAPI document.
 *
 * ARCHITECTURE §6 and DEC-0009 rule 3: this tier's request and response types
 * are *generated*, never mirrored. The `Health` type below is therefore a
 * known defect with a known fix — it is a hand-written mirror of
 * `meridian.adapters.router.app.Health`, and it exists only because there is
 * no generator step yet. When one lands, this file is deleted rather than
 * edited.
 *
 * Everything here is transport. DEC-0009 rule 2 keeps application logic and
 * data access out of this tier: the module calls the Python API and returns
 * what it said, and makes no decision about what the answer means.
 */

/** Liveness of the `meridian-router` process. Mirrors `Health` in the API. */
export type Health = {
  status: "ok";
};

/** Where `meridian-router` listens. Deployment binds it to local-only
 * connections, so the Node tier is the sole ingress (DEC-0009 rule 1). */
const DEFAULT_BASE_URL = "http://127.0.0.1:8000";

export function apiBaseUrl(): string {
  return process.env.NEXT_PUBLIC_MERIDIAN_API_URL ?? DEFAULT_BASE_URL;
}

/**
 * `GET /health`.
 *
 * @param fetchImpl injectable for tests; defaults to the platform `fetch`.
 * @throws Error when the API answers with a non-2xx status. It throws rather
 * than returning a degraded value so a caller cannot mistake "unreachable" for
 * "unhealthy" — P-6 degrades visibly.
 */
export async function getHealth(
  fetchImpl: typeof fetch = fetch,
): Promise<Health> {
  const response = await fetchImpl(`${apiBaseUrl()}/health`);
  if (!response.ok) {
    throw new Error(`GET /health failed with status ${response.status}`);
  }
  return (await response.json()) as Health;
}
