import { describe, expect, it } from "vitest";
import type { components } from "./generated/api";
import { originText } from "./integrationPlan";
import {
  closedTag,
  confirmLine,
  docLabel,
  ratingTag,
  readinessLine,
  reviewedAt,
  reviewProblem,
  systemReviewLines,
} from "./systemReview";

type ComponentsOut = components["schemas"]["ComponentsOut"];
type Review = components["schemas"]["SystemReviewOut"];
type Finding = components["schemas"]["PlanFindingOut"];
type Plan = components["schemas"]["IntegrationPlanOut"];

const AT = new Date(2026, 11, 7, 14, 21).toISOString();

const plan = (p: Partial<Plan> = {}): Plan => ({
  id: "ip",
  state: "draft",
  scenario_count: 9,
  work_order_count: 4,
  waiting_items: 0,
  waiting_suggestions: 0,
  running: false,
  ...p,
});

const finding = (f: Partial<Finding> = {}): Finding => ({
  document_id: "d1",
  document_name: "Converter adapter",
  document_type: "low-level TDD",
  document_state: "ratified",
  block_id: "b1",
  item: "CD-PRI4-02",
  rating: "blocking",
  gates: true,
  note: "The unit differs.",
  state: "open",
  reason: null,
  ...f,
});

const review = (r: Partial<Review> = {}): Review => ({
  state: "done",
  reviewed_at: AT,
  dependencies: 12,
  scenarios: 9,
  open: [],
  closed: [],
  changed: [],
  failed_reason: null,
  ...r,
});

// Eight components, as in the mockup; only the fields the part reads matter.
const data = (d: Partial<ComponentsOut> = {}): ComponentsOut => ({
  components: Array.from({ length: 8 }, (_, n) => ({
    id: `C${n}`,
    name: `C${n}`,
  })) as ComponentsOut["components"],
  cycles: [],
  edges: [],
  problems: [],
  integration_plan: plan(),
  integration_ready: { ready: true, not_ready: [], reason: null },
  system_review: review({ state: "none", reviewed_at: null }),
  system_review_ready: {
    ready: true,
    reason: null,
    dependencies: 12,
    scenarios: 9,
  },
  ...d,
});

const off = (reason: string) => ({
  ready: false,
  reason,
  dependencies: 12,
  scenarios: 9,
});

describe("reviewedAt", () => {
  it("gives the day, the month and the local time", () => {
    expect(reviewedAt(AT)).toBe("7 Dec, 14:21");
    expect(reviewedAt(new Date(2026, 8, 3, 9, 5).toISOString())).toBe(
      "3 Sep, 09:05",
    );
  });
});

// Intent (spec "The pages"): each state of the part, with its words and tags.
describe("systemReviewLines", () => {
  it("has no part without an integration plan", () => {
    expect(
      systemReviewLines(data({ integration_plan: null, system_review: null })),
    ).toBeNull();
  });

  it("cannot start: the button off with the first reason of the start rule", () => {
    const l = systemReviewLines(
      data({
        system_review_ready: off("The integration plan has no work order yet"),
      }),
    );
    expect(l?.reviewed).toBeNull();
    expect(l?.button).toEqual({
      text: "Review all plans",
      off: "The integration plan has no work order yet.",
    });
  });

  it("can start: the button on", () => {
    expect(systemReviewLines(data())?.button).toEqual({
      text: "Review all plans",
      off: null,
    });
  });

  it("running: the run's words and no button", () => {
    const l = systemReviewLines(
      data({ system_review: review({ state: "running" }) }),
    );
    expect(l?.running).toBe("The agent is reviewing all plans.");
    expect(l?.button).toBeNull();
    expect(l?.reviewed).toBeNull();
  });

  it("done with findings: the time, the tag, the counts and the groups", () => {
    const api = finding({
      document_id: "d2",
      document_name: "Meridian API",
      document_type: "plan",
      item: "WO-PRI2-04",
    });
    const ip = finding({
      document_id: "ip",
      document_name: "Integration plan",
      document_type: "integration plan",
      document_state: "draft",
      item: "SYS-PRI-06",
      rating: "advisory",
      gates: false,
    });
    const l = systemReviewLines(
      data({
        system_review: review({
          open: [finding(), api, ip],
          closed: [
            finding({ state: "accepted" }),
            finding({ state: "rejected", reason: "It is right." }),
          ],
        }),
        system_review_ready: off("Nothing changed since this review"),
      }),
    );
    expect(l?.reviewed).toBe("Reviewed 7 Dec, 14:21");
    expect(l?.tag).toEqual({ kind: "you", text: "2 block Ratify" });
    expect(l?.counts).toBe(
      "3 findings open · 12 dependencies and 9 scenarios read",
    );
    expect(l?.groups.map((g) => [g.name, g.meta, g.findings.length])).toEqual([
      ["Converter adapter", "low-level TDD · ratified", 1],
      ["Meridian API", "plan · ratified", 1],
      ["Integration plan", "draft", 1],
    ]);
    expect(l?.groups[0].href).toBe("/documents/d1");
    expect(l?.closed).toBe("2 closed findings");
    expect(l?.changed).toEqual([]);
    expect(l?.button).toEqual({
      text: "Review all plans",
      off: "Nothing changed since this review.",
    });
  });

  it("done with nothing found", () => {
    const l = systemReviewLines(
      data({
        system_review: review({
          dependencies: 1,
          scenarios: 1,
          closed: [finding({ state: "accepted" })],
        }),
      }),
    );
    expect(l?.tag).toEqual({ kind: "ok", text: "no finding open" });
    expect(l?.counts).toBe("1 dependency and 1 scenario read");
    expect(l?.closed).toBe("1 closed finding");
  });

  it("done with advisory findings only: no tag, the counts", () => {
    const l = systemReviewLines(
      data({
        system_review: review({
          open: [finding({ rating: "advisory", gates: false })],
        }),
      }),
    );
    expect(l?.tag).toBeNull();
    expect(l?.counts).toBe(
      "1 finding open · 12 dependencies and 9 scenarios read",
    );
  });

  it("out of date: the tag, the changed documents, the button again", () => {
    const changed = [
      { id: "d2", name: "Meridian API", document_type: "plan" },
      { id: "d1", name: "Converter adapter", document_type: "low-level TDD" },
    ];
    const l = systemReviewLines(
      data({
        system_review: review({
          state: "out-of-date",
          open: [finding()],
          changed,
        }),
      }),
    );
    expect(l?.reviewed).toBe("Reviewed 7 Dec, 14:21");
    expect(l?.tag).toEqual({ kind: "work", text: "out of date" });
    expect(l?.changed).toEqual(changed);
    expect(l?.groups).toEqual([]);
    expect(l?.button).toEqual({ text: "Review all plans again", off: null });
  });

  it("failed: the reason above the last succeeded review", () => {
    const l = systemReviewLines(
      data({
        system_review: review({
          state: "failed",
          failed_reason:
            "A document changed while the review ran: review all plans again",
        }),
      }),
    );
    expect(l?.failed).toBe(
      "The last review failed: A document changed while the review ran: review all plans again.",
    );
    expect(l?.reviewed).toBe("Reviewed 7 Dec, 14:21");
    expect(l?.tag).toEqual({ kind: "ok", text: "no finding open" });
    expect(l?.button).toEqual({ text: "Review all plans", off: null });
  });

  it("failed with no review before: the reason alone", () => {
    const l = systemReviewLines(
      data({
        system_review: review({
          state: "failed",
          reviewed_at: null,
          failed_reason: "The agent stopped",
        }),
      }),
    );
    expect(l?.failed).toBe("The last review failed: The agent stopped.");
    expect(l?.reviewed).toBeNull();
    expect(l?.tag).toBeNull();
  });
});

describe("tags and labels", () => {
  it("rates a finding: blocking in red, advisory with a ring", () => {
    expect(ratingTag(finding())).toEqual({ kind: "you", text: "blocking" });
    expect(ratingTag(finding({ rating: "advisory", gates: false }))).toEqual({
      kind: "none",
      text: "advisory",
    });
  });
  it("closes a finding as fixed or rejected", () => {
    expect(closedTag(finding({ state: "accepted" }))).toEqual({
      kind: "ok",
      text: "fixed",
    });
    expect(closedTag(finding({ state: "rejected" }))).toEqual({
      kind: "none",
      text: "rejected",
    });
  });
  it("names a changed document with its type, once", () => {
    expect(
      docLabel({ id: "d", name: "Meridian API", document_type: "plan" }),
    ).toBe("Meridian API plan");
    expect(
      docLabel({
        id: "d",
        name: "Integration plan",
        document_type: "integration plan",
      }),
    ).toBe("integration plan");
  });
  it("counts what the run reads, in the confirmation", () => {
    expect(confirmLine(data())).toBe(
      "An agent reads the 12 dependencies between the 8 components and the 9 system scenarios, in one run. It writes each finding on the document that must change: a low-level TDD, a plan, the TDD or the integration plan. Those documents stay ratified.",
    );
  });
});

// Intent (spec "The Work queue section"): until the integration plan is ratified, the first
// cause that holds, with a link to it; nothing when there is nothing to start.
describe("readinessLine", () => {
  const not = (cause: string) => `Not ready to start: ${cause}`;
  it("1. the integration plan is not written, once the queue has entries", () => {
    const d = data({ integration_plan: null, system_review: null });
    expect(readinessLine(d, true)).toEqual({
      text: not("the integration plan is not written."),
      href: "#integration-plan",
    });
    expect(readinessLine(d, false)).toBeNull();
  });
  it("2. the plans are not reviewed together", () => {
    expect(readinessLine(data())).toEqual({
      text: not("the plans are not reviewed together."),
      href: "#system-review",
    });
    expect(
      readinessLine(
        data({ system_review: review({ state: "failed", reviewed_at: null }) }),
      )?.text,
    ).toBe(not("the plans are not reviewed together."));
  });
  it("2. … or the review is out of date", () => {
    expect(
      readinessLine(
        data({
          system_review: review({
            state: "out-of-date",
            open: [finding()],
            changed: [{ id: "d", name: "A", document_type: "plan" }],
          }),
        }),
      ),
    ).toEqual({
      text: not("the review of all plans is out of date."),
      href: "#system-review",
    });
  });
  it("3. blocking findings are open", () => {
    const open = [
      finding(),
      finding(),
      finding({ rating: "advisory", gates: false }),
    ];
    expect(readinessLine(data({ system_review: review({ open }) }))).toEqual({
      text: not("2 blocking findings of the review of all plans are open."),
      href: "#system-review",
    });
    expect(
      readinessLine(data({ system_review: review({ open: [finding()] }) }))
        ?.text,
    ).toBe(not("1 blocking finding of the review of all plans is open."));
  });
  it("4. the integration plan is not ratified", () => {
    expect(readinessLine(data({ system_review: review() }))).toEqual({
      text: not("the integration plan is not ratified."),
      href: "/documents/ip",
    });
  });
  it("none once the integration plan is ratified", () => {
    expect(
      readinessLine(
        data({ integration_plan: plan({ state: "ratified" }) }),
        true,
      ),
    ).toBeNull();
  });
});

// Intent (spec "The pages"): "Before the work can start" says that the plans are not reviewed
// together, or counts the blocking findings, until the integration plan is ratified.
describe("reviewProblem", () => {
  it("is the not-reviewed line before a current review", () => {
    expect(reviewProblem(data())).toEqual({
      text: "The plans are not reviewed together.",
      href: "#system-review",
    });
    expect(
      reviewProblem(
        data({
          system_review: review({
            state: "out-of-date",
            changed: [{ id: "d", name: "A", document_type: "plan" }],
          }),
        }),
      )?.text,
    ).toBe("The plans are not reviewed together.");
  });
  it("counts the blocking findings", () => {
    expect(
      reviewProblem(
        data({ system_review: review({ open: [finding(), finding()] }) }),
      )?.text,
    ).toBe("2 blocking findings of the review of all plans are open.");
    expect(
      reviewProblem(data({ system_review: review({ open: [finding()] }) }))
        ?.text,
    ).toBe("1 blocking finding of the review of all plans is open.");
  });
  it("is none after a clean review, with no plan, or once ratified", () => {
    expect(reviewProblem(data({ system_review: review() }))).toBeNull();
    expect(
      reviewProblem(data({ integration_plan: null, system_review: null })),
    ).toBeNull();
    expect(
      reviewProblem(data({ integration_plan: plan({ state: "ratified" }) })),
    ).toBeNull();
  });
});

// Intent (spec "The findings"): a finding of the review of all plans says where it came from
// and what it holds.
describe("originText for the review of all plans", () => {
  it("gives the review's time and what an open blocking finding holds", () => {
    const open = { open: true, gates: true };
    expect(originText("Integration plan", "low-level-tdd", AT, open)).toBe(
      "From the review of all plans (7 Dec, 14:21). It holds the integration plan's Ratify until it is closed. A reject is final while nothing changes.",
    );
    expect(originText(null, undefined, AT, open)).toBe(
      "From the review of all plans (7 Dec, 14:21). It holds the integration plan's Ratify until it is closed. A reject is final while nothing changes.",
    );
  });
  it("claims no Ratify hold for an advisory finding", () => {
    expect(originText(null, undefined, AT, { open: true, gates: false })).toBe(
      "From the review of all plans (7 Dec, 14:21). A reject is final while nothing changes.",
    );
  });
  it("gives only where a closed finding came from", () => {
    for (const gates of [true, false])
      expect(originText(null, undefined, AT, { open: false, gates })).toBe(
        "From the review of all plans (7 Dec, 14:21).",
      );
  });
});
