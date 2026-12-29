import { describe, expect, it } from "vitest";
import type { components } from "./generated/api";
import {
  countsLine,
  dependsOnNothing,
  notYetLines,
  offReason,
  originText,
  problemHref,
  sectionState,
  startRule,
  waitGroups,
} from "./integrationPlan";

type ComponentsOut = components["schemas"]["ComponentsOut"];
type NotReady = components["schemas"]["NotReadyOut"];
type Plan = components["schemas"]["IntegrationPlanOut"];

const notReady = (name: string, reason: NotReady["reason"]): NotReady => ({
  component: name,
  name,
  reason,
});

const plan = (p: Partial<Plan> = {}): Plan => ({
  id: "ip",
  state: "draft",
  scenario_count: 9,
  work_order_count: 4,
  waiting_items: 2,
  waiting_suggestions: 0,
  running: false,
  ...p,
});

// Eight components, as in the mockup; only the fields the section reads matter.
const data = (d: Partial<ComponentsOut>): ComponentsOut => ({
  components: Array.from({ length: 8 }, (_, n) => ({
    id: `C${n}`,
    name: `C${n}`,
  })) as ComponentsOut["components"],
  cycles: [],
  edges: [],
  problems: [],
  integration_plan: null,
  integration_ready: { ready: false, not_ready: [], reason: null },
  system_review: null,
  system_review_ready: {
    ready: false,
    reason: null,
    dependencies: 0,
    scenarios: 0,
  },
  ...d,
});

// Intent (spec "The pages"): the section shows the start rule until every component plan is
// ratified, then the button, then the plan; a plan with no work order (a run wrote nothing)
// shows the button again.
describe("sectionState", () => {
  it("is blocked while a component plan is not ratified", () => {
    const d = data({
      integration_ready: {
        ready: false,
        not_ready: [notReady("Meridian API", "no plan")],
        reason: "Not ready",
      },
    });
    expect(sectionState(d)).toBe("blocked");
  });
  it("is ready when the API says the start rule holds", () => {
    expect(
      sectionState(
        data({
          integration_ready: { ready: true, not_ready: [], reason: null },
        }),
      ),
    ).toBe("ready");
  });
  it("is exists when the plan has work orders", () => {
    expect(
      sectionState(
        data({
          integration_plan: plan(),
          integration_ready: { ready: true, not_ready: [], reason: null },
        }),
      ),
    ).toBe("exists");
  });
  it("is ready again when the plan has no work order", () => {
    expect(
      sectionState(
        data({
          integration_plan: plan({ work_order_count: 0 }),
          integration_ready: { ready: true, not_ready: [], reason: null },
        }),
      ),
    ).toBe("ready");
  });
  // Final review 1: a run stores the plan as a suggestion, so the plan has no work order
  // while it waits or while the run works; the button must not offer a second run.
  it("is exists while a suggestion waits or the agent writes it", () => {
    const waits = "The integration plan has a suggestion that waits on you";
    expect(
      sectionState(
        data({
          integration_plan: plan({
            work_order_count: 0,
            waiting_suggestions: 1,
          }),
          integration_ready: { ready: false, not_ready: [], reason: waits },
        }),
      ),
    ).toBe("exists");
    expect(
      sectionState(
        data({
          integration_plan: plan({ work_order_count: 0, running: true }),
          integration_ready: { ready: true, not_ready: [], reason: null },
        }),
      ),
    ).toBe("exists");
  });
});

describe("notYetLines", () => {
  it("names each component and its reason (the mockup)", () => {
    expect(
      notYetLines([
        notReady("Meridian API", "no plan"),
        notReady("Meridian web", "the plan is not ratified"),
        notReady("Meridian CLI", "no low-level TDD"),
      ]),
    ).toEqual([
      "Meridian API: no plan",
      "Meridian web: the plan is not ratified",
      "Meridian CLI: no low-level TDD",
    ]);
  });
});

describe("offReason", () => {
  it("counts the plans that must be ratified (the mockup)", () => {
    expect(
      offReason(
        data({
          integration_ready: {
            ready: false,
            not_ready: [notReady("Meridian API", "no plan")],
            reason: "Not ready",
          },
        }),
      ),
    ).toBe("Off until all 8 plans are ratified.");
  });
  // MERIDIAN-133: no component listed: the lead line (`startRule`) says why, and the button
  // points at it; the reason does not show a second time.
  it("is null when no component is listed", () => {
    expect(offReason(data({}))).toBeNull();
    const reason = "Ratify is not finished: the decisions are not recorded";
    expect(
      offReason(
        data({ integration_ready: { ready: false, not_ready: [], reason } }),
      ),
    ).toBeNull();
  });
});

// MERIDIAN-133: all component plans are ratified but the start rule holds the plan (the TDD's
// decisions are not recorded, or the TDD is a draft): the lead line is only that reason, not
// the general rule that names both.
describe("startRule", () => {
  it("is the API's reason when no component is listed", () => {
    const reason = "Ratify is not finished: the decisions are not recorded";
    expect(
      startRule(
        data({ integration_ready: { ready: false, not_ready: [], reason } }),
      ),
    ).toBe(`${reason}.`);
  });
  it("is null while a component is listed (that list is the lead)", () => {
    expect(
      startRule(
        data({
          integration_ready: {
            ready: false,
            not_ready: [notReady("Meridian API", "no plan")],
            reason: "Not ready",
          },
        }),
      ),
    ).toBeNull();
  });
});

describe("countsLine", () => {
  it("counts the scenarios, the work orders and the items (the mockup)", () => {
    expect(countsLine(plan(), "known")).toBe(
      "9 system scenarios · 4 work orders · 2 items wait on you",
    );
  });
  it("says one of each in the singular, and no item as nothing", () => {
    expect(
      countsLine(
        plan({ scenario_count: 1, work_order_count: 1, waiting_items: 1 }),
        "known",
      ),
    ).toBe("1 system scenario · 1 work order · 1 item waits on you");
    expect(countsLine(plan({ waiting_items: 0 }), "known")).toBe(
      "9 system scenarios · 4 work orders · nothing waits on you",
    );
  });
  // Final review 1: with no work order yet, the counts would say "nothing waits on you".
  it("says what the plan waits for while it has no work order", () => {
    const empty = { scenario_count: 0, work_order_count: 0, waiting_items: 0 };
    expect(countsLine(plan({ ...empty, running: true }), "known")).toBe(
      "The agent is writing it",
    );
    for (const waits of ["known", "not read"] as const)
      expect(
        countsLine(plan({ ...empty, waiting_suggestions: 1 }), waits),
      ).toBe("A suggestion waits on you");
  });
  it("hides the suggestion of a marked project, which waits for nobody", () => {
    const empty = { scenario_count: 0, work_order_count: 0, waiting_items: 0 };
    expect(
      countsLine(plan({ ...empty, waiting_suggestions: 1 }), "nobody"),
    ).toBe("0 system scenarios · 0 work orders · nothing waits on you");
  });
  it("does not say what waits when the progress was not read", () => {
    expect(countsLine(plan({ waiting_items: 0 }), "not read")).toBe(
      "9 system scenarios · 4 work orders",
    );
  });
});

describe("waitGroups", () => {
  it("groups the waits by component, each id with its plan (the mockup)", () => {
    const groups = waitGroups([
      {
        component: "COMP-PRI-01",
        name: "Meridian web",
        work_orders: [
          { id: "WO-PRI1-02", plan_id: "p1" },
          { id: "WO-PRI1-04", plan_id: "p1" },
        ],
      },
      {
        component: "COMP-PRI-05",
        name: "Authoring service",
        work_orders: ["01", "02", "03", "04"].map((n) => ({
          id: `WO-PRI5-${n}`,
          plan_id: "p5",
        })),
      },
    ]);
    expect(
      groups.map((g) => `${g.name}: ${g.parts.map((p) => p.text).join("")}`),
    ).toEqual([
      "Meridian web: WO-PRI1-02, WO-PRI1-04",
      "Authoring service: WO-PRI5-01 to 04",
    ]);
    expect(groups[1].parts.filter((p) => p.href).map((p) => p.href)).toEqual([
      "/documents/p5#block-WO-PRI5-01",
      "/documents/p5#block-WO-PRI5-04",
    ]);
  });
  it("leaves an id with no plan as text", () => {
    const [g] = waitGroups([
      {
        component: "C",
        name: "Store",
        work_orders: [{ id: "WO-X-01", plan_id: null }],
      },
    ]);
    expect(g.parts).toEqual([{ text: "WO-X-01", href: null }]);
  });
});

// Intent: a TDD's finding that came from its integration plan says so; it is not a
// low-level TDD.
describe("originText", () => {
  it("names the integration plan", () => {
    expect(originText("Integration plan", "low-level-tdd")).toBe(
      "From the integration plan",
    );
  });
  it("names the child document of any other origin", () => {
    expect(originText("Store", "low-level-tdd")).toBe(
      "From the low-level TDD of Store",
    );
    expect(originText("Store", undefined)).toBe(
      "From the child document of Store",
    );
  });
});

// Intent (spec "The pages"): each line of "Before the work can start" comes with a link; the
// "not written" line has no document yet, so it goes to the section that starts the plan.
describe("problemHref", () => {
  it("links the line of a document to it", () => {
    expect(
      problemHref({
        kind: "integration-plan-not-ratified",
        text: "The integration plan is not ratified.",
        document_id: "ip",
      }),
    ).toBe("/documents/ip");
  });
  it("links the 'not written' line to the Integration plan section", () => {
    expect(
      problemHref({
        kind: "no-integration-plan",
        text: "The integration plan is not written.",
        document_id: null,
      }),
    ).toBe("#integration-plan");
  });
  it("gives no link to another line with no document", () => {
    expect(
      problemHref({ kind: "cycle", text: "A cycle.", document_id: null }),
    ).toBeNull();
  });
});

describe("dependsOnNothing", () => {
  it("is true for an empty or missing depends_on", () => {
    expect(dependsOnNothing({ depends_on: "" })).toBe(true);
    expect(dependsOnNothing({ depends_on: "  " })).toBe(true);
    expect(dependsOnNothing({ title: "Serve" })).toBe(true);
  });
  it("is false when it names a work order, or with no fields", () => {
    expect(dependsOnNothing({ depends_on: "IWO-ACME-01" })).toBe(false);
    expect(dependsOnNothing(null)).toBe(false);
  });
});
