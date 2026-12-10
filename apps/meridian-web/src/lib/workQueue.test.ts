import { describe, expect, it } from "vitest";
import type { components } from "./generated/api";
import {
  builtLine,
  builtStatus,
  confirmLines,
  tierNote,
  waitingLines,
  waveHeader,
  woRange,
} from "./workQueue";

type Queue = components["schemas"]["QueueOut"];
type Preview = components["schemas"]["QueuePreviewOut"];
type Reason = Preview["not_in_queue"][number]["reason"];
type Group = components["schemas"]["WaitingGroupOut"];

const entry = (work_order: string) => ({
  plan_id: "p",
  work_order,
  title: "t",
  component: "COMP-PRI-04",
  component_name: "Converter adapter",
  needs: [],
  moved: false,
  earlier: null,
  later: null,
  tier: null,
  tier_reason: null,
  tier_set: false,
});

const preview = (components: number, out: [string, Reason][]): Preview => ({
  components,
  not_in_queue: out.map(([name, reason]) => ({
    component: name,
    name,
    reason,
    document_id: null,
  })),
});

const group = (g: Partial<Group>): Group => ({
  component: "COMP-PRI-05",
  component_name: "Authoring service",
  kind: "no-low-level",
  subject: "COMP-PRI-07",
  subject_name: "Meridian store",
  provider_name: "",
  document_id: "tdd",
  work_orders: [],
  ...g,
});

const wos = (prefix: string, numbers: number[]) =>
  numbers.map((n) => `${prefix}-${String(n).padStart(2, "0")}`);

const queue = (q: Partial<Queue>): Queue => ({
  built_at: "2026-12-06T14:40:00",
  built_by: "human:owner",
  plans: [],
  not_in_queue: [],
  waves: [],
  waiting: [],
  notices: [],
  notes: [],
  ...q,
});

describe("waveHeader", () => {
  it("counts one work order", () => {
    expect(waveHeader({ wave: 1, entries: [entry("WO-PRI4-01")] })).toBe(
      "1 work order",
    );
  });
  it("says that the work orders of a wave can run at the same time", () => {
    expect(
      waveHeader({
        wave: 2,
        entries: [entry("WO-PRI4-02"), entry("WO-PRI4-09")],
      }),
    ).toBe("2 work orders, can run at the same time");
  });
});

describe("woRange", () => {
  it("gives a repeated prefix only its number", () => {
    expect(woRange(["WO-PRI4-01", "WO-PRI4-02", "WO-PRI4-10"])).toBe(
      "WO-PRI4-01, 02, 10",
    );
  });
  it("names a run of three or more by its ends", () => {
    expect(
      woRange(wos("WO-PRI5", [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13])),
    ).toBe("WO-PRI5-01 to 13");
  });
  it("leaves out the component of a work order of another component", () => {
    expect(woRange(["COMP-PRI-05/WO-PRI5-01", "WO-PRI3-02"])).toBe(
      "WO-PRI5-01, WO-PRI3-02",
    );
  });
});

describe("tierNote", () => {
  const tiered = {
    ...entry("WO-PRI4-01"),
    tier: "small" as const,
    tier_reason: "One module, no new contract.",
  };
  it("gives the plan's reason", () => {
    expect(tierNote(tiered)).toBe("One module, no new contract.");
  });
  it("says that the owner set the tier, in place of the reason", () => {
    expect(tierNote({ ...tiered, tier_set: true })).toBe("set by you");
  });
  it("is empty when the plan gave no reason", () => {
    expect(tierNote({ ...tiered, tier_reason: null })).toBe("");
  });
});

describe("waitingLines", () => {
  it("joins the subjects of one component and kind (the mockup's first line)", () => {
    const [line, ...rest] = waitingLines(
      queue({
        waiting: [
          group({ work_orders: wos("WO-PRI5", [1, 2, 3, 4, 5, 6, 7]) }),
          group({
            subject: "COMP-PRI-06",
            subject_name: "Document model",
            work_orders: wos("WO-PRI5", [8, 9, 10, 11, 12, 13]),
          }),
        ],
      }),
    );
    expect(rest).toEqual([]);
    expect(`${line.who} ${line.what}`).toBe(
      "13 work orders of the Authoring service wait for a low-level TDD of Meridian store and Document model",
    );
    expect(line.workOrders).toBe("WO-PRI5-01 to 13");
    expect(line.fixes).toEqual([
      { id: "tdd", text: "Start the low-level TDDs on the TDD page" },
    ]);
  });

  it("names the component of the waiting work orders it waits on", () => {
    const [line] = waitingLines(
      queue({
        plans: [
          {
            id: "COMP-PRI-05",
            name: "Authoring service",
            plan_id: "a",
            plan_state: "ratified",
          },
        ],
        waiting: [
          group({
            component: "COMP-PRI-03",
            component_name: "Draft runner",
            kind: "waits-on",
            subject: "COMP-PRI-05/WO-PRI5-03",
            subject_name: "WO-PRI5-03 of the Authoring service",
            document_id: null,
            work_orders: ["WO-PRI3-02", "WO-PRI3-01"],
          }),
          group({
            component: "COMP-PRI-03",
            component_name: "Draft runner",
            kind: "waits-on",
            subject: "COMP-PRI-05/WO-PRI5-01",
            subject_name: "WO-PRI5-01 of the Authoring service",
            document_id: null,
            work_orders: ["WO-PRI3-08"],
          }),
        ],
      }),
    );
    expect(`${line.who} ${line.what}`).toBe(
      "3 work orders of the Draft runner wait for work orders of the Authoring service that are waiting",
    );
    expect(line.workOrders).toBe("WO-PRI3-01, 02, 08");
    expect(line.waitsOn).toBe("WO-PRI5-01, 03");
    expect(line.fixes).toEqual([]);
  });

  it("says each kind in words, singular for one work order", () => {
    const one = (g: Partial<Group>) => {
      const [line] = waitingLines(
        queue({
          waiting: [
            group({
              component: "COMP-PRI-03",
              component_name: "Draft runner",
              work_orders: ["WO-PRI3-06"],
              ...g,
            }),
          ],
        }),
      );
      return `${line.who} ${line.what}`;
    };
    expect(
      one({
        kind: "gap",
        subject: "no flow builds CON-PRI-05.render_markdown",
        provider_name: "Authoring service",
      }),
    ).toBe(
      "1 work order of the Draft runner waits for a flow that builds CON-PRI-05.render_markdown in Authoring service",
    );
    expect(
      one({
        kind: "gap",
        subject: "no flow builds CON-PRI-09.set_marks: provider not known",
      }),
    ).toBe(
      "1 work order of the Draft runner waits for a flow that builds CON-PRI-09.set_marks: provider not known; set it in the TDD",
    );
    // a queue stored before the gap kept its provider: no name, and no false "not known"
    expect(
      one({
        kind: "gap",
        subject: "no flow builds CON-PRI-05.render_markdown",
      }),
    ).toBe(
      "1 work order of the Draft runner waits for a flow that builds CON-PRI-05.render_markdown",
    );
    expect(
      one({ kind: "plan-not-ratified", subject_name: "Authoring service" }),
    ).toBe(
      "1 work order of the Draft runner waits for a ratified plan of Authoring service",
    );
    expect(one({ kind: "no-plan", subject_name: "Meridian API" })).toBe(
      "1 work order of the Draft runner waits for a plan of Meridian API",
    );
    expect(
      one({ kind: "low-level-not-ratified", subject_name: "Meridian web" }),
    ).toBe(
      "1 work order of the Draft runner waits for a ratified low-level TDD of Meridian web",
    );
  });

  it("links each document that fixes a cause", () => {
    const [plan, gap, unknown] = waitingLines(
      queue({
        waiting: [
          group({
            kind: "plan-not-ratified",
            subject_name: "Converter adapter",
            document_id: "p4",
            work_orders: ["WO-PRI5-01"],
          }),
          group({
            kind: "gap",
            subject: "no flow builds CON-PRI-05.render_markdown",
            provider_name: "Meridian store",
            document_id: "low7",
            work_orders: ["WO-PRI5-02"],
          }),
          group({
            component: "COMP-PRI-03",
            component_name: "Draft runner",
            kind: "gap",
            subject: "no flow builds CON-PRI-09.set_marks: provider not known",
            document_id: "tdd",
            work_orders: ["WO-PRI3-06"],
          }),
        ],
      }),
    );
    expect(plan.fixes).toEqual([
      { id: "p4", text: "Open the Converter adapter plan" },
    ]);
    // the provider's low-level TDD, not the one of the work orders that wait
    expect(gap.fixes).toEqual([
      { id: "low7", text: "Open the Meridian store low-level TDD" },
    ]);
    expect(unknown.fixes).toEqual([{ id: "tdd", text: "Open the TDD" }]);
  });
});

describe("confirmLines", () => {
  it("lists the components that are not in the queue, by reason (the mockup)", () => {
    expect(
      confirmLines(
        preview(8, [
          ["Meridian API", "no-plan"],
          ["Meridian web", "no-plan"],
          ["Meridian store", "no-low-level"],
          ["Document model", "no-low-level"],
          ["Meridian CLI", "no-low-level"],
        ]),
      ),
    ).toEqual({
      lead: "3 of 8 components have a ratified plan. These are not in the queue:",
      groups: [
        "Meridian API, Meridian web: no plan",
        "Meridian store, Document model, Meridian CLI: no low-level TDD",
      ],
    });
  });
  it("names a plan or a low-level TDD that is not ratified", () => {
    expect(
      confirmLines(
        preview(2, [
          ["Meridian web", "low-level-not-ratified"],
          ["Converter adapter", "plan-not-ratified"],
        ]),
      ).groups,
    ).toEqual([
      "Converter adapter: the plan is not ratified",
      "Meridian web: the low-level TDD is not ratified",
    ]);
  });
  it("says so when every component has a ratified plan", () => {
    expect(confirmLines(preview(2, []))).toEqual({
      lead: "All 2 components have a ratified plan.",
      groups: [],
    });
  });
});

describe("builtLine", () => {
  const q = queue({
    built_at: new Date(2026, 11, 6, 14, 40).toISOString(),
    plans: ["Converter adapter", "Authoring service", "Draft runner"].map(
      (name) => ({
        id: name,
        name,
        plan_id: name,
        plan_state: "ratified",
      }),
    ),
    not_in_queue: [
      ["Meridian API", "no-plan"],
      ["Meridian web", "no-plan"],
      ["Meridian store", "no-low-level"],
      ["Document model", "no-low-level"],
      ["Meridian CLI", "no-low-level"],
    ].map(([name, reason]) => ({
      component: name,
      name,
      reason: reason as "no-plan",
      document_id: null,
    })),
  });

  it("says when, from which plans, and what is not in the queue (the mockup)", () => {
    expect(builtLine(q, new Date(2026, 11, 6, 18, 0))).toBe(
      "Built today at 14:40 from 3 ratified plans: Converter adapter, Authoring service, Draft runner. Not in the queue: Meridian API and Meridian web (no plan); Meridian store, Document model and Meridian CLI (no low-level TDD).",
    );
  });
  it("gives the date of an earlier day, and one plan in the singular", () => {
    expect(
      builtLine(
        queue({
          built_at: new Date(2026, 11, 5, 9, 5).toISOString(),
          plans: [q.plans[2]],
        }),
        new Date(2026, 11, 6, 8, 0),
      ),
    ).toBe(
      "Built on 5 December 2026 at 09:05 from 1 ratified plan: Draft runner.",
    );
  });
});

// Intent (spec "The work queue"): the integration work orders wait in words, and the build
// line names the integration plan, whether it is in the queue or not.
describe("the integration plan in the queue", () => {
  const notQueued = (subject: string, name: string, reason: string) =>
    group({
      component: "integration",
      component_name: "Integration plan",
      kind: "wait-not-queued",
      subject,
      subject_name: `${subject} of the ${name}, which is not in the queue (${reason})`,
      provider_name: name,
      document_id: `plan-${name}`,
      work_orders: ["IWO-ACME-01"],
    });

  it("says a wait that is not in the queue, with its full text", () => {
    const [line] = waitingLines(
      queue({
        waiting: [notQueued("WO-ST-01", "Store", "the plan is not ratified")],
      }),
    );
    expect(`${line.who} ${line.what}`).toBe(
      "1 work order of the integration plan waits for WO-ST-01 of the Store, which is not in the queue (the plan is not ratified)",
    );
    expect(line.workOrders).toBe("IWO-ACME-01");
    expect(line.fixes).toEqual([
      { id: "plan-Store", text: "Open the document" },
    ]);
  });

  it("names the integration plan as the work orders it waits on", () => {
    const [line] = waitingLines(
      queue({
        waiting: [
          group({
            component: "integration",
            component_name: "Integration plan",
            kind: "waits-on",
            subject: "integration/IWO-ACME-01",
            work_orders: ["IWO-ACME-02"],
          }),
        ],
      }),
    );
    expect(`${line.who} ${line.what}`).toBe(
      "1 work order of the integration plan waits for work orders of the integration plan that are waiting",
    );
  });

  const built = (q: Partial<Queue>) =>
    builtLine(
      queue({
        built_at: new Date(2026, 11, 6, 16, 5).toISOString(),
        plans: [
          { id: "S", name: "Store", plan_id: "S", plan_state: "ratified" },
        ],
        ...q,
      }),
      new Date(2026, 11, 6, 18, 0),
    );

  it("says why the integration plan is not in the queue", () => {
    const out = (reason: Reason) => [
      {
        component: "integration",
        name: "Integration plan",
        reason,
        document_id: null,
      },
    ];
    expect(built({ not_in_queue: out("no integration plan") })).toBe(
      "Built today at 16:05 from 1 ratified plan: Store. Not in the queue: Integration plan (not written).",
    );
    expect(
      built({ not_in_queue: out("the integration plan is not ratified") }),
    ).toBe(
      "Built today at 16:05 from 1 ratified plan: Store. Not in the queue: Integration plan (not ratified).",
    );
  });

  it("names the ratified integration plan when its work orders are in the queue", () => {
    const iwo = {
      ...entry("IWO-ACME-01"),
      component: "integration",
      component_name: "Integration plan",
    };
    expect(built({ waves: [{ wave: 2, entries: [iwo] }] })).toBe(
      "Built today at 16:05 from 1 ratified plan: Store, and the ratified integration plan.",
    );
  });
});

describe("builtStatus", () => {
  it("says the queue is built, then each rebuild note", () => {
    expect(
      builtStatus([
        "WO-PRI4-09 went back to wave 2: WO-PRI4-01 must come first",
      ]),
    ).toBe(
      "The work queue is built. WO-PRI4-09 went back to wave 2: WO-PRI4-01 must come first.",
    );
  });
});
