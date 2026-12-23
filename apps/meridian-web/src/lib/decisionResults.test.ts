import { describe, expect, it } from "vitest";
import {
  actsOff,
  type DecisionFinding,
  type Decisions,
  leadLine,
  othersLine,
  waitingLine,
} from "./decisionResults";

type Result = Decisions["results"][number]["result"];

const finding = (over: Partial<DecisionFinding> = {}) =>
  ({ id: "f1", decision_id: "d1", waits: true, ...over }) as DecisionFinding;

const view = (results: Result[], over: Partial<Decisions> = {}): Decisions => ({
  checked: results.length + (over.others ?? 0),
  results: results.map((result, i) => ({
    decision_id: `d${i}`,
    outcome: "",
    applies: [],
    result,
  })),
  findings: [],
  others: 0,
  failed: null,
  acts: { on: true, why: null },
  check_again: { on: true, why: null },
  ...over,
});

describe("leadLine", () => {
  const read =
    "The review read the change against each decision that applies to this module.";
  it("counts the decisions that the change touches by their result", () => {
    expect(leadLine(view(["obeyed", "obeyed", "obeyed", "not_obeyed"]))).toBe(
      `${read} 4 decisions are about code that the change touches: 3 are obeyed, 1 is not obeyed.`,
    );
    expect(leadLine(view(["not_checked", "deferred"]))).toBe(
      `${read} 2 decisions are about code that the change touches: 1 is deferred, 1 is not checked.`,
    );
  });
  it("says one decision in the singular", () =>
    expect(leadLine(view(["obeyed"]))).toBe(
      `${read} 1 decision is about code that the change touches: it is obeyed.`,
    ));
  it("counts nothing when the change touches none", () =>
    expect(leadLine(view([], { others: 3 }))).toBe(read));
  it("does not say that the review read when it gave no answer", () => {
    expect(leadLine(view([], { failed: "down" }))).toBeNull();
    expect(leadLine(view([]))).toBe("No decision applies to this module.");
  });
});

describe("othersLine", () => {
  it("counts the decisions that the change does not touch", () => {
    expect(othersLine(view(["obeyed"], { others: 10 }))).toBe(
      "10 more decisions apply to this module. The change does not touch what they are about.",
    );
    expect(othersLine(view(["obeyed"], { others: 1 }))).toBe(
      "1 more decision applies to this module. The change does not touch what it is about.",
    );
    expect(othersLine(view([], { others: 2 }))).toBe(
      "2 decisions apply to this module. The change does not touch what they are about.",
    );
    expect(othersLine(view(["obeyed"]))).toBeNull();
  });
});

describe("waitingLine", () => {
  it("counts the decisions with a finding that waits, each one time", () => {
    const findings = [
      finding(),
      finding({ id: "f2" }),
      finding({ id: "f3", decision_id: "d2", waits: false }),
    ];
    expect(waitingLine(view([], { findings }))).toBe("1 decision waits on you");
    findings.push(finding({ id: "f4", decision_id: "d3" }));
    expect(waitingLine(view([], { findings }))).toBe("2 decisions wait on you");
  });
  it("is null when none waits, or no check ran", () => {
    expect(
      waitingLine(view([], { findings: [finding({ waits: false })] })),
    ).toBeNull();
    expect(waitingLine(null)).toBeNull();
  });
});

describe("actsOff", () => {
  it("gives the reason of the server", () =>
    expect(actsOff({ on: false, why: "The run is merged" }, finding())).toBe(
      "The run is merged",
    ));
  it("is off for a finding that the agent acts on first, also when the acts are on", () =>
    expect(actsOff({ on: true, why: null }, finding({ waits: false }))).toBe(
      "The agent works on the findings first.",
    ));
  it("is null when the person can act", () =>
    expect(actsOff({ on: true, why: null }, finding())).toBeNull());
});
