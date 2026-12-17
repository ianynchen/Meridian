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
    doing: "drafting",
    noun: "draft",
    next_follows: false,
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
    expect(
      runStatusText(
        run("running", { verb: "revise", doing: "revising", noun: "revision" }),
      ),
    ).toBe("The agent is revising…");
    expect(
      runStatusText(
        run("running", { verb: "review", doing: "reviewing", noun: "review" }),
      ),
    ).toBe("The agent is reviewing…");
    expect(
      runStatusText(
        run("failed", {
          verb: "revise",
          doing: "revising",
          noun: "revision",
          reason: "timeout",
        }),
      ),
    ).toBe("The revision failed: timeout");
    expect(
      runStatusText(
        run("failed", {
          verb: "review",
          doing: "reviewing",
          noun: "review",
          reason: "timeout",
        }),
      ),
    ).toBe("The review failed: timeout");
  });

  it("is empty when the run succeeded", () => {
    expect(runStatusText(run("succeeded"))).toBe("");
  });
  it("shows the result line of a succeeded run", () => {
    const result =
      "Narrow re-check: 0 blocking; 2 advisory listed (not required for Ratify)";
    expect(
      runStatusText(
        run("succeeded", {
          verb: "review",
          doing: "reviewing",
          noun: "review",
          result,
        }),
      ),
    ).toBe(result);
  });
  it("names the extract and detail runs", () => {
    expect(
      runStatusText(
        run("running", {
          verb: "extract",
          doing: "extracting features",
          noun: "extraction",
        }),
      ),
    ).toBe("The agent is extracting features…");
    expect(
      runStatusText(
        run("running", {
          verb: "detail",
          doing: "drafting details",
          noun: "details draft",
        }),
      ),
    ).toBe("The agent is drafting details…");
  });
  it("names the options run", () => {
    expect(
      runStatusText(
        run("running", {
          verb: "options",
          doing: "proposing options",
          noun: "options",
        }),
      ),
    ).toBe("The agent is proposing options…");
    expect(
      runStatusText(
        run("failed", {
          verb: "options",
          doing: "proposing options",
          noun: "options",
          reason: "timeout",
        }),
      ),
    ).toBe("The options failed: timeout");
  });
  it("names the design and details runs", () => {
    expect(
      runStatusText(
        run("running", {
          verb: "design",
          doing: "running a design round",
          noun: "design round",
        }),
      ),
    ).toBe("The agent is running a design round…");
    expect(
      runStatusText(
        run("failed", {
          verb: "design",
          doing: "running a design round",
          noun: "design round",
          reason: "timeout",
        }),
      ),
    ).toBe("The design round failed: timeout");
    expect(
      runStatusText(
        run("running", {
          verb: "design-details",
          doing: "drafting the details",
          noun: "details draft",
        }),
      ),
    ).toBe("The agent is drafting the details…");
    expect(
      runStatusText(
        run("failed", {
          verb: "design-details",
          doing: "drafting the details",
          noun: "details draft",
          reason: "x",
        }),
      ),
    ).toBe("The details draft failed: x");
  });

  it("names the decisions run", () => {
    expect(
      runStatusText(
        run("running", {
          verb: "decisions",
          doing: "recording the decisions",
          noun: "decision records",
        }),
      ),
    ).toBe("The agent is recording the decisions…");
    expect(
      runStatusText(
        run("failed", {
          verb: "decisions",
          doing: "recording the decisions",
          noun: "decision records",
          reason: "x",
        }),
      ),
    ).toBe("The decision records failed: x");
  });

  it("names the low-level design run", () => {
    expect(
      runStatusText(
        run("running", {
          verb: "low-level-design",
          doing: "running a design round",
          noun: "design round",
        }),
      ),
    ).toBe("The agent is running a design round…");
    expect(
      runStatusText(
        run("failed", {
          verb: "low-level-design",
          doing: "running a design round",
          noun: "design round",
          reason: "x",
        }),
      ),
    ).toBe("The design round failed: x");
  });
});

describe("research verb", () => {
  it("names the research run and shows its result line", () => {
    expect(
      runStatusText(
        run("running", {
          verb: "research",
          doing: "researching",
          noun: "research",
        }),
      ),
    ).toBe("The agent is researching…");
    expect(
      runStatusText(
        run("failed", {
          verb: "research",
          doing: "researching",
          noun: "research",
          reason: "x",
        }),
      ),
    ).toBe("The research failed: x");
    expect(
      runStatusText(
        run("succeeded", {
          verb: "research",
          doing: "researching",
          noun: "research",
          result: "Research: 2 facts on 3 subjects.",
        }),
      ),
    ).toBe("Research: 2 facts on 3 subjects.");
  });
});

describe("research-skip verb", () => {
  it("names the research check, and shows why it failed", () => {
    expect(
      runStatusText(
        run("running", {
          verb: "research-skip",
          doing: "checking which research is needed",
          noun: "research check",
        }),
      ),
    ).toBe("The agent is checking which research is needed…");
    expect(
      runStatusText(
        run("failed", {
          verb: "research-skip",
          doing: "checking which research is needed",
          noun: "research check",
          reason: "x",
        }),
      ),
    ).toBe("The research check failed: x");
  });
});

describe("system-review verb", () => {
  it("names the review of all plans", () => {
    expect(
      runStatusText(
        run("running", {
          verb: "system-review",
          doing: "reviewing all plans",
          noun: "all-plans review",
        }),
      ),
    ).toBe("The agent is reviewing all plans…");
  });
});

describe("plan verb", () => {
  it("names the plan run, and shows why a plan was not written", () => {
    expect(
      runStatusText(
        run("running", {
          verb: "plan",
          doing: "writing the plan",
          noun: "plan run",
        }),
      ),
    ).toBe("The agent is writing the plan…");
    expect(
      runStatusText(
        run("failed", {
          verb: "plan",
          doing: "writing the plan",
          noun: "plan run",
          reason: "x",
        }),
      ),
    ).toBe("The plan run failed: x");
    expect(
      runStatusText(
        run("succeeded", {
          verb: "plan",
          doing: "writing the plan",
          noun: "plan run",
          result: "Not written.",
        }),
      ),
    ).toBe("Not written.");
  });
});

describe("plan-fix verb", () => {
  it("names the fix run and keeps the page polling between the runs of the loop", () => {
    expect(
      runStatusText(
        run("running", {
          verb: "plan-fix",
          doing: "fixing the blocking findings of the review",
          noun: "fix run",
        }),
      ),
    ).toBe("The agent is fixing the blocking findings of the review…");
    expect(
      keepsPolling(
        run("succeeded", {
          verb: "review",
          doing: "reviewing",
          noun: "review",
          fix_loop_pending: true,
        }),
      ),
    ).toBe(true);
    expect(
      keepsPolling(
        run("succeeded", {
          verb: "review",
          doing: "reviewing",
          noun: "review",
        }),
      ),
    ).toBe(false);
    expect(
      runStatusText(
        run("succeeded", {
          verb: "review",
          doing: "reviewing",
          noun: "review",
          fix_loop_pending: true,
        }),
      ),
    ).toBe("The review-fix loop goes on: the next run starts by itself…");
  });
});

describe("consistency verb", () => {
  it("says what the agent does", () => {
    expect(
      runStatusText(
        run("running", {
          verb: "consistency",
          doing: "checking the round's changes against the document",
          noun: "consistency pass",
          next_follows: true,
        }),
      ),
    ).toBe("The agent is checking the round's changes against the document…");
  });
});

describe("the words of a run", () => {
  it("come from the run, not from a list in the portal", () => {
    expect(
      runStatusText(
        run("running", { verb: "lookup", doing: "looking up a fact" }),
      ),
    ).toBe("The agent is looking up a fact…");
  });
});

describe("keepsPolling", () => {
  it("polls after any run whose next run follows by itself", () => {
    expect(keepsPolling(run("succeeded", { next_follows: true }))).toBe(true);
  });

  it("polls while a run is running, and after a builder run (its review follows)", () => {
    expect(keepsPolling(null)).toBe(false);
    expect(keepsPolling(run("running"))).toBe(true);
    expect(keepsPolling(run("succeeded"))).toBe(false);
    expect(
      keepsPolling(
        run("succeeded", {
          verb: "builder",
          doing: "listing what a builder would have to guess",
          noun: "builder pass",
          next_follows: true,
        }),
      ),
    ).toBe(true);
    expect(
      keepsPolling(
        run("failed", {
          verb: "builder",
          doing: "listing what a builder would have to guess",
          noun: "builder pass",
          next_follows: true,
        }),
      ),
    ).toBe(true);
    expect(
      keepsPolling(
        run("succeeded", {
          verb: "consistency",
          doing: "checking the round's changes against the document",
          noun: "consistency pass",
          next_follows: true,
        }),
      ),
    ).toBe(true);
  });

  it("polls after a review until its explain session writes the explanations", () => {
    const review = { verb: "review", doing: "reviewing", noun: "review" };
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
        run("succeeded", {
          verb: "review",
          doing: "reviewing",
          noun: "review",
          owner_brief_pending: true,
        }),
      ),
    ).toBe(true);
  });
});
