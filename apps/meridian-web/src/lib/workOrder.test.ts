import { describe, expect, it } from "vitest";
import type { components } from "./generated/api";
import {
  briefLine,
  findingCounts,
  pollsWorkOrder,
  roundsLine,
  tierLine,
  walkGroups,
  workOrderHref,
} from "./workOrder";

type WorkOrder = components["schemas"]["WorkOrderOut"];

const step = (path: string, group: string) => ({
  path,
  group,
  sentence: "",
  added: 1,
  removed: 0,
  href: null,
});

function wo(over: Partial<WorkOrder> = {}): WorkOrder {
  return {
    state: "pr_open",
    head_sha: "9c2e41b0000",
    tier_start: "small",
    tier_now: "standard",
    model_start: "haiku",
    model_now: "sonnet",
    rounds_pre: 2,
    rounds_post: 5,
    cap: 5,
    brief: null,
    brief_due: false,
    brief_failed: null,
    findings: [],
    ...over,
  } as WorkOrder;
}

const brief = (sha: string) =>
  ({
    sha,
    overview: "",
    tests: "",
    security: "",
    effort: 2,
    effort_why: "",
    walk: [],
  }) as WorkOrder["brief"];

describe("pollsWorkOrder", () => {
  it("polls a polled state or a due brief, not a quiet run or no run", () => {
    expect(pollsWorkOrder(null)).toBe(false);
    expect(pollsWorkOrder(wo({ state: "coding" }))).toBe(true);
    expect(pollsWorkOrder(wo({ state: "pr_brief" }))).toBe(true);
    expect(pollsWorkOrder(wo())).toBe(false);
    expect(pollsWorkOrder(wo({ brief_due: true }))).toBe(true);
  });
});

describe("briefLine", () => {
  it("says why there is no brief", () => {
    expect(briefLine(wo())).toBe(
      "The review brief is written when the PR waits on you.",
    );
    expect(briefLine(wo({ brief_due: true }))).toBe(
      "The review brief waits for a slot.",
    );
    expect(briefLine(wo({ brief_failed: "the model timed out" }))).toBe(
      "The review brief failed: the model timed out",
    );
  });
  it("names an older head, and is silent for the current brief", () => {
    expect(briefLine(wo({ brief: brief("4f10a2e1234") }))).toBe(
      "for 4f10a2e, the head is now 9c2e41b",
    );
    expect(briefLine(wo({ brief: brief("9c2e41b0000") }))).toBeNull();
  });
});

describe("tierLine", () => {
  it("shows both tiers with their models, or one", () => {
    expect(tierLine(wo())).toBe("small → standard (haiku, then sonnet)");
    expect(tierLine(wo({ tier_start: "standard" }))).toBe("standard (sonnet)");
    expect(tierLine(wo({ model_start: null, model_now: null }))).toBe(
      "small → standard",
    );
    expect(tierLine(wo({ tier_start: "standard", model_now: null }))).toBe(
      "standard",
    );
  });
});

describe("roundsLine", () => {
  it("shows the rounds before and after the PR", () => {
    expect(roundsLine(wo())).toBe("before the PR 2 of 5 · after it 5 of 5");
  });
});

describe("findingCounts", () => {
  it("counts open and closed", () => {
    const f = (open: boolean) => ({ open }) as WorkOrder["findings"][number];
    expect(
      findingCounts(wo({ findings: [f(true), f(false), f(false)] })),
    ).toEqual({ open: 1, closed: 2 });
  });
});

describe("walkGroups", () => {
  it("joins consecutive steps of a group and numbers on", () => {
    const v = wo({
      brief: {
        ...brief("9c2e41b0000"),
        walk: [
          step("a", "G1"),
          step("b", "G1"),
          step("c", "G2"),
          step("d", "G1"),
        ],
      },
    } as Partial<WorkOrder>);
    expect(
      walkGroups(v).map((g) => [g.group, g.steps.map((s) => s.path)]),
    ).toEqual([
      ["G1", ["a", "b"]],
      ["G2", ["c"]],
      ["G1", ["d"]],
    ]);
    expect(walkGroups(wo())).toEqual([]);
  });
});

describe("workOrderHref", () => {
  it("links the page with the TDD id", () => {
    expect(workOrderHref("p1", "t1", "WO-ORD-01")).toBe(
      "/projects/p1/plans/work/WO-ORD-01?tdd=t1",
    );
  });
});
