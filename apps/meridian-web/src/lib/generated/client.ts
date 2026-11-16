/**
 * The typed client for `meridian-api`, built with `openapi-fetch` over
 * `api.d.ts`, which `pnpm gen:api` generates from `openapi.json`
 * (ARCHITECTURE §6, DEC-0009 rule 3: types are generated, never mirrored).
 *
 * Everything here is transport. DEC-0009 rule 2 keeps application logic and
 * data access out of this tier: the module calls the Python API and returns
 * what it said, and makes no decision about what the answer means.
 */
import createClient from "openapi-fetch";
import type { paths } from "./api";

/** Where `meridian-api` listens. Deployment binds it to local-only
 * connections, so the Node tier is the sole ingress (DEC-0009 rule 1). */
const DEFAULT_BASE_URL = "http://127.0.0.1:8000";

export function apiBaseUrl(): string {
  return process.env.NEXT_PUBLIC_MERIDIAN_API_URL ?? DEFAULT_BASE_URL;
}

/** @param fetchImpl injectable for tests; defaults to the platform `fetch`. */
export function createApi(fetchImpl?: typeof fetch) {
  return createClient<paths>({
    baseUrl: apiBaseUrl(),
    ...(fetchImpl ? { fetch: fetchImpl } : {}),
  });
}

/** `GET /documents/{document_id}`. */
export function getDocument(id: string, fetchImpl?: typeof fetch) {
  return createApi(fetchImpl).GET("/documents/{document_id}", {
    params: { path: { document_id: id } },
  });
}

/** The message of an API error body (`ErrorOut` or a 422 validation list). */
export function errorDetail(error: unknown): string {
  const detail = (error as { detail?: unknown } | undefined)?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail.map((d) => (d as { msg: string }).msg).join("; ");
  }
  return "The request failed.";
}
