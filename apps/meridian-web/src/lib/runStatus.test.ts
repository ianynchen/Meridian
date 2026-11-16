import { describe, expect, it } from "vitest";
import type { RunOut } from "./runStatus";
import { runStatusText } from "./runStatus";

function run(state: string, over: Partial<RunOut> = {}): RunOut {
  return {
    id: "r1",
    verb: "draft",
    state,
    reason: null,
    attempts: 1,
    started_at: "2026-11-16T00:00:00Z",
    ended_at: null,
    ...over,
  };
}

describe("runStatusText", () => {
  it("is empty when there is no run", () => {
    expect(runStatusText(null)).toBe("");
  });

  it("says the agent is drafting while running, with no attempt count", () => {
    expect(runStatusText(run("running"))).toBe("The agent is drafting…");
  });

  it("gives the reason when the run failed", () => {
    expect(runStatusText(run("failed", { reason: "no budget" }))).toBe(
      "The draft failed: no budget",
    );
  });

  it("is empty when the run succeeded", () => {
    expect(runStatusText(run("succeeded"))).toBe("");
  });
});
