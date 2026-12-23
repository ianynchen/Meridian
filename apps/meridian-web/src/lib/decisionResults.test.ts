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
  it("counts the checked decisions, and by result those that the change touches", () => {
    const touched = ["obeyed", "obeyed", "obeyed", "not_obeyed"] as const;
    expect(leadLine(view([...touched], { others: 10 }))).toBe(
      "The review checked the change against the 14 decisions that apply to this module. 4 decisions are about code that the change touches: 3 are obeyed, 1 is not obeyed.",
    );
  });
  it("says one decision in the singular", () => {
    expect(leadLine(view(["obeyed"]))).toBe(
      "The review checked the change against the 1 decision that applies to this module. 1 decision is about code that the change touches: it is obeyed.",
    );
    expect(leadLine(view([], { others: 1 }))).toBe(
      "The review checked the change against the 1 decision that applies to this module.",
    );
  });
  it("counts a decision that was not checked apart", () => {
    expect(leadLine(view(["deferred", "not_checked"], { others: 2 }))).toBe(
      "The review checked the change against 3 of the 4 decisions that apply to this module. 1 decision is about code that the change touches: it is deferred. 1 decision was not checked.",
    );
    expect(leadLine(view(["not_checked", "not_checked"]))).toBe(
      "2 decisions apply to this module. 2 decisions were not checked.",
    );
  });
  it("says that no decision applies, but not when the check gave no answer", () => {
    expect(leadLine(view([]))).toBe("No decision applies to this module.");
    expect(leadLine(view([], { failed: "down" }))).toBeNull();
  });
});

describe("othersLine", () => {
  it("counts the decisions that the change does not touch", () => {
    expect(othersLine(view(["obeyed"], { others: 10 }))).toBe(
      "The change does not touch what the other 10 decisions are about.",
    );
    expect(othersLine(view(["obeyed"], { others: 1 }))).toBe(
      "The change does not touch what the other decision is about.",
    );
    expect(othersLine(view([], { others: 2 }))).toBe(
      "The change does not touch what the 2 decisions are about.",
    );
    expect(othersLine(view([], { others: 1 }))).toBe(
      "The change does not touch what the decision is about.",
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
