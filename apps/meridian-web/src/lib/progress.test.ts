import { describe, expect, it } from "vitest";
import {
  closedText,
  type Filter,
  filterText,
  groups,
  hrefOf,
  lead,
  needChoices,
  nextStep,
  ordersOf,
  type Place,
  type ProjectProgress,
  refusalText,
  shown,
  waitsText,
  where,
  withWaits,
} from "./progress";

const place = (text: string, to: Partial<Place> = {}): Place => ({
  text,
  document_id: null,
  tdd_id: null,
  work_order: null,
  count: 0,
  ...to,
});
const project = (over: Partial<ProjectProgress> = {}): ProjectProgress => ({
  id: "p1",
  title: "Refund page",
  state: "in_progress",
  system: { id: "s1", name: "Shop", source: "chosen", missing: null },
  stages: [],
  where: [],
  more: 0,
  waits: [],
  waiting: 0,
  ready: null,
  agent_working: false,
  paused: false,
  orders_done: 0,
  orders: 0,
  by_component: [],
  needs: [],
  needed_by: [],
  mark: null,
  error: null,
  ...over,
});
const counts = {
  done: 0,
  in_progress: 0,
  not_started: 0,
  stopped: 0,
  waits: 0,
  ready: 0,
};
const none = { id: null, name: null, source: "none" as const, missing: null };

describe("groups", () => {
  it("keeps the API's order, one group for each system, and names the group with none", () => {
    const list = [
      project({ id: "a" }),
      project({ id: "b" }),
      project({
        id: "c",
        system: { id: "s2", name: "Tax", source: "tdd", missing: null },
      }),
      project({ id: "d", system: none }),
    ];
    expect(
      groups(list).map((g) => [g.name, g.href, g.projects.map((p) => p.id)]),
    ).toEqual([
      ["Shop", "/systems/s1", ["a", "b"]],
      ["Tax", "/systems/s2", ["c"]],
      ["System not known yet", null, ["d"]],
    ]);
    expect(groups([])).toEqual([]);
  });
});

describe("hrefOf", () => {
  it("goes to the work order, the document, or the Plans page", () => {
    expect(hrefOf("p1", place("x", { tdd_id: "t", work_order: "WO-1" }))).toBe(
      "/projects/p1/plans/work/WO-1?tdd=t",
    );
    expect(hrefOf("p1", place("x", { document_id: "d", tdd_id: "t" }))).toBe(
      "/documents/d",
    );
    expect(hrefOf("p1", place("x", { tdd_id: "t" }))).toBe(
      "/projects/p1/plans",
    );
    expect(hrefOf("p1", place("x"))).toBeNull();
  });
});

describe("lead", () => {
  it("counts the projects of each state, with no part that is 0", () => {
    expect(lead({ ...counts, done: 1, in_progress: 3, not_started: 1 })).toBe(
      "5 projects: 1 done, 3 in progress, 1 not started.",
    );
    expect(lead({ ...counts, stopped: 1 })).toBe("1 project: 1 stopped.");
  });
});

describe("the filters", () => {
  const list = [
    project({ id: "waits", waiting: 2 }),
    project({ id: "ready", ready: place("Start wave 1", { tdd_id: "t" }) }),
    project({ id: "other" }),
  ];
  it("show only the projects that match, or all", () => {
    const ids = (f: Filter | null) => shown(list, f).map((p) => p.id);
    expect(ids(null)).toEqual(["waits", "ready", "other"]);
    expect(ids("waits")).toEqual(["waits"]);
    expect(ids("ready")).toEqual(["ready"]);
  });
  it("say their count", () => {
    expect(filterText("waits", 1)).toBe("1 waits on you");
    expect(filterText("waits", 2)).toBe("2 wait on you");
    expect(filterText("ready", 1)).toBe("1 is ready to start");
    expect(filterText("ready", 0)).toBe("0 are ready to start");
  });
});

describe("where", () => {
  const order = (text: string, id: string) =>
    place(text, { tdd_id: "t", work_order: id });
  it("gives the document of a stage", () => {
    expect(
      where(project({ where: [place("TDD: draft", { document_id: "d" })] })),
    ).toEqual({
      stages: [{ text: "TDD: draft", href: "/documents/d" }],
      orders: [],
    });
  });
  it("says the work orders in good English, each with its id apart", () => {
    const found = where(
      project({
        orders: 7,
        orders_done: 4,
        where: [
          place("Work orders: 4 of 7 done", { tdd_id: "t" }),
          order("WO-PAY-05 review, repo order-api", "WO-PAY-05"),
          order("WO-PAY-06 passes, repo review", "WO-PAY-06"),
          order("WO-PAY-07 Writing the review brief", "WO-PAY-07"),
        ],
      }),
    );
    expect(found.stages).toEqual([
      { text: "4 of 7 work orders done", href: "/projects/p1/plans" },
    ]);
    expect(found.orders).toEqual([
      {
        id: "WO-PAY-05",
        text: "in review, repo order-api",
        href: "/projects/p1/plans/work/WO-PAY-05?tdd=t",
      },
      {
        id: "WO-PAY-06",
        text: "passes, repo review",
        href: "/projects/p1/plans/work/WO-PAY-06?tdd=t",
      },
      {
        id: "WO-PAY-07",
        text: "writing the review brief",
        href: "/projects/p1/plans/work/WO-PAY-07?tdd=t",
      },
    ]);
  });
});

describe("what waits, and the next step", () => {
  const order = (tag: string) =>
    place(`WO-1 ${tag}, repo api`, {
      tdd_id: "t",
      work_order: "WO-1",
      count: 1,
    });
  it("names the pull requests when nothing else waits", () => {
    expect(waitsText([order("passes")])).toBe(
      "1 pull request is ready to merge",
    );
    expect(waitsText([order("passes"), order("passes")])).toBe(
      "2 pull requests are ready to merge",
    );
  });
  it("adds the counts of the places, and has no text for no place", () => {
    const tdd = place("T (TDD)", { document_id: "d", count: 2 });
    expect(waitsText([order("passes"), tdd])).toBe("3 items wait on you");
    expect(waitsText([order("failed")])).toBe("1 item waits on you");
    expect(waitsText([])).toBe("");
  });
  it("goes to the page where the owner can start the step", () => {
    const next = (p: Place) => nextStep(project({ ready: p }));
    expect(next(place("Draft the PRD", { document_id: "d" }))).toEqual({
      text: "Next: draft the PRD",
      href: "/documents/d",
    });
    // the integration plan is started on the Plans page, not on its parent document
    expect(
      next(
        place("Start the integration plan", { document_id: "d", tdd_id: "t" }),
      )?.href,
    ).toBe("/projects/p1/plans");
    // a work order that is built by hand has no run, so it has no page
    expect(
      next(
        place("Build WO-INT-01 by hand", {
          tdd_id: "t",
          work_order: "WO-INT-01",
        }),
      ),
    ).toEqual({
      text: "Next: build WO-INT-01 by hand",
      href: "/projects/p1/plans",
    });
    expect(nextStep(project())).toBeNull();
  });
  it("says Next only before an action, and gives a reason as it is", () => {
    const text = (t: string) =>
      nextStep(project({ ready: place(t, { tdd_id: "t" }) }));
    for (const reason of [
      "Payment API names no repo",
      "No token for pull requests on github.com",
      "Build server names no repo", // a component's name can start with a verb
      "Start page names no repo",
    ])
      expect(text(reason)).toEqual({
        text: reason,
        href: "/projects/p1/plans",
      });
    for (const action of [
      "Ratify the PRD",
      "Draft the PRD",
      "Start the integration plan",
      "Start wave 2",
      "Build the work queue",
      "Build the work queue again",
      "Build WO-INT-01 by hand",
      "Resume the development",
      "Close the ticket of WO-1",
      "Make the tickets first: WO-1 has no ticket",
      "Confirm the check command of api",
      "Use an SSH URL for api",
      "Give the repo of the module orders in Systems",
    ])
      expect(text(action)?.text).toBe(
        `Next: ${action[0].toLowerCase()}${action.slice(1)}`,
      );
  });
});

describe("closedText", () => {
  const mark = (kind: "done" | "stopped", by = "human:ian") => ({
    kind,
    by,
    at: "2026-12-12T12:00:00Z",
  });
  it("says how a project ended, or that it did not start", () => {
    expect(
      closedText(project({ state: "done", orders: 7, orders_done: 7 })),
    ).toBe("7 of 7 work orders done");
    expect(
      closedText(
        project({
          state: "stopped",
          orders: 9,
          orders_done: 2,
          mark: mark("stopped"),
        }),
      ),
    ).toBe("Stopped by you on 12 December, at 2 of 9 work orders");
    expect(closedText(project({ state: "done", mark: mark("done") }))).toBe(
      "Marked as done by you on 12 December",
    );
    expect(closedText(project({ state: "not_started" }))).toBe(
      "The PRD has no text yet",
    );
  });
});

describe("needChoices", () => {
  it("offers each project that is not this one and not there already", () => {
    const need = {
      id: "b",
      title: "Tax",
      state: "done" as const,
      not_complete: null,
    };
    const self = project({ id: "a", needs: [need] });
    const all = [
      self,
      project({ id: "b" }),
      project({ id: "c", title: "Pay" }),
    ];
    expect(needChoices(all, self)).toEqual([{ value: "c", label: "Pay" }]);
    expect(needChoices([self], self)).toEqual([]);
  });
});

describe("refusalText", () => {
  it("says what a circle is, and leaves each other refusal as it is", () => {
    expect(refusalText("Refund page → Payment API → Refund page")).toBe(
      "This makes a circle: Refund page → Payment API → Refund page",
    );
    expect(refusalText("An agent works on this project")).toBe(
      "An agent works on this project",
    );
  });
});

describe("ordersOf", () => {
  const p = project({
    by_component: [
      { id: "COMP-1", done: 2, orders: 2 },
      { id: "COMP-2", done: 1, orders: 3 },
      { id: "COMP-3", done: 0, orders: 1 },
    ],
  });
  it("gives the work orders done of one component, with its state", () => {
    expect(ordersOf(p, "COMP-1")).toEqual({ kind: "ok", text: "2 of 2 done" });
    expect(ordersOf(p, "COMP-2")).toEqual({
      kind: "work",
      text: "1 of 3 done",
    });
    expect(ordersOf(p, "COMP-3")).toEqual({
      kind: "none",
      text: "0 of 1 done",
    });
    expect(ordersOf(p, "COMP-9")).toEqual({
      kind: "none",
      text: "not started",
    });
    expect(ordersOf(project({ error: "progress not read" }), "COMP-1")).toEqual(
      { kind: "none", text: "not read" },
    );
  });
});

describe("withWaits", () => {
  const data = {
    components: [
      { id: "C1", low_level_id: "l1", plan_id: "p1", waiting: 9 },
      { id: "C2", low_level_id: null, plan_id: null, waiting: 9 },
    ],
    integration_plan: { id: "i", waiting_items: 9 },
  } as unknown as Parameters<typeof withWaits>[0];
  const counts = (waits: Place[]) => {
    const found = withWaits(data, waits);
    return [
      ...found.components.map((c) => c.waiting),
      found.integration_plan?.waiting_items,
    ];
  };
  it("takes the counts of the components and of the integration plan from the project", () => {
    expect(
      counts([
        place("l", { document_id: "l1", count: 2 }),
        place("p", { document_id: "p1", count: 1 }),
        place("i", { document_id: "i", count: 4 }),
        place("prd", { document_id: "x", count: 5 }),
      ]),
    ).toEqual([3, 0, 4]);
  });
  it("has none for a marked project, which waits for nobody", () => {
    expect(counts([])).toEqual([0, 0, 0]);
  });
});
