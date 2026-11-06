import { describe, expect, it } from "vitest";
import { apiBaseUrl, getHealth } from "./client";

function stubFetch(status: number, body: unknown): typeof fetch {
  return (async () =>
    new Response(JSON.stringify(body), {
      status,
      headers: { "content-type": "application/json" },
    })) as unknown as typeof fetch;
}

describe("getHealth", () => {
  it("returns what the API said, so the page renders the API's answer and not its own", async () => {
    await expect(getHealth(stubFetch(200, { status: "ok" }))).resolves.toEqual({
      status: "ok",
    });
  });

  it("throws on a non-2xx answer rather than degrading silently (P-6)", async () => {
    await expect(getHealth(stubFetch(503, {}))).rejects.toThrow("status 503");
  });
});

describe("apiBaseUrl", () => {
  it("defaults to the local-only address meridian-router is bound to (DEC-0009 rule 1)", () => {
    expect(apiBaseUrl()).toContain("127.0.0.1");
  });
});
