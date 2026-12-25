import { describe, expect, it } from "vitest";
import { saveAnswer } from "./reviewQualityApi";

const quality = { results: [] };
const reply = (status: number, body?: unknown) =>
  new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
/** An API whose write and read answer so; `calls` has what it was asked. */
function api(put: () => Response, get: () => Response) {
  const calls: string[] = [];
  const fetchImpl = (async (request: Request) => {
    calls.push(`${request.method} ${new URL(request.url).search}`);
    return request.method === "PUT" ? put() : get();
  }) as typeof fetch;
  return {
    calls,
    save: () => saveAnswer("tdd", "a1", { right: true }, fetchImpl),
  };
}
const down = () => {
  throw new TypeError("Failed to fetch");
};
const LOST =
  "Your answer is saved, but the page could not read the results again.";

describe("saveAnswer", () => {
  it("saves, then reads the results of the type again", async () => {
    const { calls, save } = api(
      () => reply(204),
      () => reply(200, quality),
    );
    expect(await save()).toEqual({ saved: true, quality, error: "" });
    expect(calls).toEqual(["PUT ", "GET ?doc_type=tdd"]);
  });

  it("a refusal or a lost write is not saved, and nothing is read", async () => {
    const refused = api(
      () => reply(422, { detail: "No." }),
      () => reply(200, quality),
    );
    expect(await refused.save()).toEqual({ saved: false, error: "No." });
    expect(refused.calls).toHaveLength(1);
    const lost = await api(down, () => reply(200, quality)).save();
    expect(lost).toEqual({ saved: false, error: "TypeError: Failed to fetch" });
  });

  it("says that the answer is saved when only the read fails", async () => {
    const saved = { saved: true, error: LOST };
    expect(await api(() => reply(204), down).save()).toEqual(saved);
    expect(
      await api(
        () => reply(204),
        () => reply(503, { detail: "Down." }),
      ).save(),
    ).toEqual(saved);
  });
});
