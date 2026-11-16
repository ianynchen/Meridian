import { describe, expect, it } from "vitest";
import { apiBaseUrl, getDocument } from "./client";

describe("getDocument", () => {
  it("calls GET /documents/{id} on the API base URL and returns what the API said", async () => {
    const seen: Request[] = [];
    const fetchImpl = (async (request: Request) => {
      seen.push(request);
      return new Response(JSON.stringify({ state: "drafting" }), {
        status: 200,
        headers: { "content-type": "application/json" },
      });
    }) as unknown as typeof fetch;

    const result = await getDocument("abc", fetchImpl);

    expect(seen[0]?.method).toBe("GET");
    expect(seen[0]?.url).toBe(`${apiBaseUrl()}/documents/abc`);
    expect(result.data).toEqual({ state: "drafting" });
  });
});

describe("apiBaseUrl", () => {
  it("defaults to the local-only address meridian-api is bound to (DEC-0009 rule 1)", () => {
    expect(apiBaseUrl()).toContain("127.0.0.1");
  });
});
