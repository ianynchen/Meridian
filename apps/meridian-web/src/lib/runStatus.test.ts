import { describe, expect, it } from "vitest";
import type { RunOut } from "./runStatus";
import { keepsPolling, runStatusText } from "./runStatus";

function run(state: string, over: Partial<RunOut> = {}): RunOut {
  return {
    id: "r1",
    verb: "draft",
    state,
    reason: null,
    result: null,
    attempts: 1,
    started_at: "2026-11-16T00:00:00Z",
    ended_at: null,
    explain_pending: false,
    owner_brief_pending: false,
    fix_loop_pending: false,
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

  it("names the revise and review verbs", () => {
    expect(runStatusText(run("running", { verb: "revise" }))).toBe(
      "The agent is revising…",
    );
    expect(runStatusText(run("running", { verb: "review" }))).toBe(
      "The agent is reviewing…",
    );
    expect(
      runStatusText(run("failed", { verb: "revise", reason: "timeout" })),
    ).toBe("The revision failed: timeout");
    expect(
      runStatusText(run("failed", { verb: "review", reason: "timeout" })),
    ).toBe("The review failed: timeout");
  });

  it("is empty when the run succeeded", () => {
    expect(runStatusText(run("succeeded"))).toBe("");
  });
  it("shows the result line of a succeeded run", () => {
    const result =
      "Narrow re-check: 0 blocking; 2 advisory listed (not required for Ratify)";
    expect(runStatusText(run("succeeded", { verb: "review", result }))).toBe(
      result,
    );
  });
  it("names the extract and detail runs", () => {
    expect(runStatusText(run("running", { verb: "extract" }))).toBe(
      "The agent is extracting features…",
    );
    expect(runStatusText(run("running", { verb: "detail" }))).toBe(
      "The agent is drafting details…",
    );
  });
  it("names the options run", () => {
    expect(runStatusText(run("running", { verb: "options" }))).toBe(
      "The agent is proposing options…",
    );
    expect(
      runStatusText(run("failed", { verb: "options", reason: "timeout" })),
    ).toBe("The options failed: timeout");
  });
  it("names the design and details runs", () => {
    expect(runStatusText(run("running", { verb: "design" }))).toBe(
      "The agent is running a design round…",
    );
    expect(
      runStatusText(run("failed", { verb: "design", reason: "timeout" })),
    ).toBe("The design round failed: timeout");
    expect(runStatusText(run("running", { verb: "design-details" }))).toBe(
      "The agent is drafting the details…",
    );
    expect(
      runStatusText(run("failed", { verb: "design-details", reason: "x" })),
    ).toBe("The details draft failed: x");
  });

  it("names the decisions run", () => {
    expect(runStatusText(run("running", { verb: "decisions" }))).toBe(
      "The agent is recording the decisions…",
    );
    expect(
      runStatusText(run("failed", { verb: "decisions", reason: "x" })),
    ).toBe("The decision records failed: x");
  });

  it("names the low-level design run", () => {
    expect(runStatusText(run("running", { verb: "low-level-design" }))).toBe(
      "The agent is running a design round…",
    );
    expect(
      runStatusText(run("failed", { verb: "low-level-design", reason: "x" })),
    ).toBe("The design round failed: x");
  });
});

describe("research verb", () => {
  it("names the research run and shows its result line", () => {
    expect(runStatusText(run("running", { verb: "research" }))).toBe(
      "The agent is researching…",
    );
    expect(
      runStatusText(run("failed", { verb: "research", reason: "x" })),
    ).toBe("The research failed: x");
    expect(
      runStatusText(
        run("succeeded", {
          verb: "research",
          result: "Research: 2 facts on 3 subjects.",
        }),
      ),
    ).toBe("Research: 2 facts on 3 subjects.");
  });
});

describe("research-skip verb", () => {
  it("names the research check, and shows why it failed", () => {
    expect(runStatusText(run("running", { verb: "research-skip" }))).toBe(
      "The agent is checking which research is needed…",
    );
    expect(
      runStatusText(run("failed", { verb: "research-skip", reason: "x" })),
    ).toBe("The research check failed: x");
  });
});

describe("system-review verb", () => {
  it("names the review of all plans", () => {
    expect(runStatusText(run("running", { verb: "system-review" }))).toBe(
      "The agent is reviewing all plans…",
    );
  });
});

describe("plan verb", () => {
  it("names the plan run, and shows why a plan was not written", () => {
    expect(runStatusText(run("running", { verb: "plan" }))).toBe(
      "The agent is writing the plan…",
    );
    expect(runStatusText(run("failed", { verb: "plan", reason: "x" }))).toBe(
      "The plan run failed: x",
    );
    expect(
      runStatusText(run("succeeded", { verb: "plan", result: "Not written." })),
    ).toBe("Not written.");
  });
});

describe("plan-fix verb", () => {
  it("names the fix run and keeps the page polling between the runs of the loop", () => {
    expect(runStatusText(run("running", { verb: "plan-fix" }))).toBe(
      "The agent is fixing the blocking findings of the review…",
    );
    expect(
      keepsPolling(
        run("succeeded", { verb: "review", fix_loop_pending: true }),
      ),
    ).toBe(true);
    expect(keepsPolling(run("succeeded", { verb: "review" }))).toBe(false);
    expect(
      runStatusText(
        run("succeeded", { verb: "review", fix_loop_pending: true }),
      ),
    ).toBe("The review-fix loop goes on: the next run starts by itself…");
  });
});

describe("consistency verb", () => {
  it("says what the agent does", () => {
    expect(runStatusText(run("running", { verb: "consistency" }))).toBe(
      "The agent is checking the round's changes against the document…",
    );
  });
});

describe("keepsPolling", () => {
  it("polls while a run is running, and after a builder run (its review follows)", () => {
    expect(keepsPolling(null)).toBe(false);
    expect(keepsPolling(run("running"))).toBe(true);
    expect(keepsPolling(run("succeeded"))).toBe(false);
    expect(keepsPolling(run("succeeded", { verb: "builder" }))).toBe(true);
    expect(keepsPolling(run("failed", { verb: "builder" }))).toBe(true);
    expect(keepsPolling(run("succeeded", { verb: "consistency" }))).toBe(true);
  });

  it("polls after a review until its explain session writes the explanations", () => {
    const review = { verb: "review" };
    expect(
      keepsPolling(run("succeeded", { ...review, explain_pending: true })),
    ).toBe(true);
    expect(
      keepsPolling(run("succeeded", { ...review, explain_pending: false })),
    ).toBe(false);
  });

  it("polls after a review until its owner brief session writes the brief", () => {
    expect(
      keepsPolling(
        run("succeeded", { verb: "review", owner_brief_pending: true }),
      ),
    ).toBe(true);
  });
});
