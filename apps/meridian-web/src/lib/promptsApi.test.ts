import { describe, expect, it } from "vitest";
import {
  oneAtATime,
  readPrompt,
  readReadiness,
  startImprovement,
  stopImprovement,
} from "./promptsApi";

const reply = (status: number, body?: unknown) =>
  new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
const api = (answer: () => Response) => {
  const calls: string[] = [];
  const fetchImpl = (async (request: Request) => {
    calls.push(`${request.method} ${new URL(request.url).pathname}`);
    return answer();
  }) as typeof fetch;
  return { calls, fetchImpl };
};
const down = () => {
  throw new TypeError("Failed to fetch");
};

describe("the calls", () => {
  it("read the readiness and the page", async () => {
    const { calls, fetchImpl } = api(() => reply(200, { ready: true }));
    expect(await readReadiness(fetchImpl)).toEqual({
      data: { ready: true },
      error: "",
    });
    await readPrompt(fetchImpl);
    expect(calls).toEqual([
      "GET /prompts/review/readiness",
      "GET /prompts/review",
    ]);
  });

  it("start and stop have no error text when they are accepted", async () => {
    const started = api(() => reply(201, { id: "i1" }));
    expect(await startImprovement(started.fetchImpl)).toBe("");
    expect(started.calls).toEqual(["POST /prompts/review/improvements"]);
    const stopped = api(() => reply(204));
    expect(await stopImprovement("i1", stopped.fetchImpl)).toBe("");
    expect(stopped.calls).toEqual([
      "POST /prompts/review/improvements/i1/stop",
    ]);
  });

  it("give the reason of a refusal, and a lost connection", async () => {
    const detail = "6 of 10 new reviews are judged";
    const refused = api(() => reply(409, { detail }));
    expect(await startImprovement(refused.fetchImpl)).toBe(detail);
    expect(await stopImprovement("i1", refused.fetchImpl)).toBe(detail);
    expect(await startImprovement(api(down).fetchImpl)).toBe(
      "TypeError: Failed to fetch",
    );
    expect(await readReadiness(api(down).fetchImpl)).toEqual({
      error: "TypeError: Failed to fetch",
    });
  });
});

describe("oneAtATime", () => {
  it("sends one request for two presses, and a new one after the answer", async () => {
    let sent = 0;
    let answer = (_: string) => {};
    const start = oneAtATime(() => {
      sent += 1;
      return new Promise<string>((resolve) => {
        answer = resolve;
      });
    });
    const both = [start(), start()];
    expect(sent).toBe(1);
    answer("no");
    expect(await Promise.all(both)).toEqual(["no", "no"]);
    start();
    expect(sent).toBe(2);
  });
});
