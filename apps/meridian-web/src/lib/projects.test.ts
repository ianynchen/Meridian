import { describe, expect, it } from "vitest";
import {
  componentCount,
  componentsOf,
  laterStages,
  planOf,
  projectOf,
  projects,
  type Summary,
  stages,
} from "./projects";

function doc(
  id: string,
  doc_type: string,
  parent_id: string | null,
  state = "ratified",
): Summary {
  return { id, doc_type, parent_id, title: id, state, running_run: null };
}

const DOCS = [
  doc("p1", "prd", null),
  doc("f1", "frd", "p1"),
  doc("t1", "tdd", "f1"),
  doc("l1", "low-level-tdd", "t1", "draft"),
  doc("l2", "low-level-tdd", "t1"),
  doc("p2", "prd", null, "draft"),
];

describe("projects", () => {
  it("makes one project for each root, with every document under it", () => {
    const all = projects(DOCS);
    expect(all.map((p) => p.id)).toEqual(["p1", "p2"]);
    expect(all[0].documents.map((d) => d.id)).toEqual([
      "p1",
      "f1",
      "t1",
      "l1",
      "l2",
    ]);
    expect(all[1].documents.map((d) => d.id)).toEqual(["p2"]);
  });

  it("finds the project of a document at any depth", () => {
    expect(projectOf(DOCS, "l2")?.id).toBe("p1");
    expect(projectOf(DOCS, "p2")?.id).toBe("p2");
    expect(projectOf(DOCS, "none")).toBeUndefined();
  });
});

describe("stages", () => {
  it("gives the seven stages, with the low-level count against the components", () => {
    const [first, second] = projects(DOCS);
    expect(
      stages(first, 8).map((s) => `${s.label}: ${s.state} ${s.text}`),
    ).toEqual([
      "Brief: ok done",
      "PRD: ok ratified",
      "FRD: ok ratified",
      "TDD: ok ratified",
      "Low-level TDDs: work 2 of 8, 1 ratified",
      "Plans: none not started",
      "Work orders: nb not built",
    ]);
    expect(stages(first, null)[4].text).toBe("2 started, 1 ratified");
    expect(
      stages(second, null)
        .slice(1, 5)
        .map((s) => s.state),
    ).toEqual(["work", "none", "none", "none"]);
  });

  // Owner, 2026-12-03: the project page shows all seven steps, as the list does; the
  // steps after the TDD come from the same stages.
  it("gives the steps after the TDD, each with the documents it counts", () => {
    const [first] = projects(DOCS);
    const later = laterStages(first, 8);
    expect(later.map((s) => s.label)).toEqual([
      "Low-level TDDs",
      "Plans",
      "Work orders",
    ]);
    expect(later.map((s) => s.text)).toEqual(
      stages(first, 8)
        .slice(4)
        .map((s) => s.text),
    );
    expect(later[0].docs.map((d) => d.doc_type)).toEqual([
      "low-level-tdd",
      "low-level-tdd",
    ]);
    expect(later[1].docs).toEqual(
      first.documents.filter((d) => d.doc_type === "plan"),
    );
    expect(later[2].docs).toEqual([]);
    // while the TDD is not read, the low-level count has no total
    expect(laterStages(first, null)[0].text).toBe("2 started, 1 ratified");
  });

  it("counts the components of every TDD, or null until each one is read", () => {
    const tdd = (n: number) =>
      ({
        child_item_section: "c",
        children: [],
        sections: [
          {
            id: "c",
            blocks: Array.from({ length: n }, (_, i) => ({
              label: `C-${i}`,
              fields: null,
            })),
          },
        ],
      }) as unknown as Parameters<typeof componentsOf>[0];
    const tdds = [doc("t1", "tdd", "f"), doc("t2", "tdd", "f")];
    expect(componentCount(tdds, { t1: tdd(2), t2: tdd(3) })).toBe(5);
    expect(componentCount(tdds, { t1: tdd(2) })).toBeNull();
    expect(componentCount([], {})).toBeNull();
  });

  it("says the low-level stage is done only when each component has a ratified one", () => {
    const done = projects([
      doc("p", "prd", null),
      doc("f", "frd", "p"),
      doc("t", "tdd", "f"),
      doc("l", "low-level-tdd", "t"),
    ])[0];
    expect(stages(done, 1)[4].state).toBe("ok");
    expect(stages(done, 2)[4].state).toBe("work");
  });
});

describe("componentsOf", () => {
  it("lists the blocks of the child item section with the child started from each", () => {
    const child = { id: "l1", item: "COMP-1", title: "Web", state: "draft" };
    const tdd = {
      child_item_section: "components",
      children: [child],
      sections: [
        {
          id: "components",
          blocks: [
            { label: "COMP-1", fields: { name: "Web" } },
            { label: "COMP-2", fields: { name: "API" } },
          ],
        },
        { id: "other", blocks: [{ label: "X", fields: null }] },
      ],
    } as unknown as Parameters<typeof componentsOf>[0];
    expect(componentsOf(tdd)).toEqual([
      { id: "COMP-1", name: "Web", child },
      { id: "COMP-2", name: "API", child: undefined },
    ]);
  });
});

describe("edge cases", () => {
  it("keeps a project whole when its root comes after its children in the list", () => {
    const [only] = projects([doc("f", "frd", "p"), doc("p", "prd", null)]);
    expect(only.documents.map((d) => d.id)).toEqual(["p", "f"]);
  });

  it("counts the ratified documents of a stage with more than one document", () => {
    const [p] = projects([
      doc("p", "prd", null),
      doc("f1", "frd", "p"),
      doc("f2", "frd", "p", "draft"),
    ]);
    expect(stages(p, null)[2]).toEqual({
      label: "FRD",
      state: "work",
      text: "1 of 2 ratified",
    });
  });

  it("gives a component with no name an empty name", () => {
    const tdd = {
      child_item_section: "components",
      children: [],
      sections: [{ id: "components", blocks: [{ label: "C-1", fields: {} }] }],
    } as unknown as Parameters<typeof componentsOf>[0];
    expect(componentsOf(tdd)).toEqual([
      { id: "C-1", name: "", child: undefined },
    ]);
  });
});

// Intent: plans are built now, so the project map must show how far they are, as it does
// for the low-level TDDs. A plan belongs to one low-level TDD. The build of the work
// orders is not built yet, and the map must still say so.
describe("the plans of a project", () => {
  const withPlans = projects([
    ...DOCS.slice(0, 5),
    doc("pl1", "plan", "l1", "draft"),
    doc("pl2", "plan", "l2"),
  ])[0];

  it("counts the plans against the low-level TDDs", () => {
    const [plans, orders] = stages(withPlans, 2).slice(5);
    expect(`${plans.label}: ${plans.state} ${plans.text}`).toBe(
      "Plans: work 2 of 2, 1 ratified",
    );
    expect(`${orders.label}: ${orders.state} ${orders.text}`).toBe(
      "Work orders: nb not built",
    );
  });

  it("says the plan stage is done only when each component has a ratified plan", () => {
    const done = projects([
      doc("p", "prd", null),
      doc("f", "frd", "p"),
      doc("t", "tdd", "f"),
      doc("l", "low-level-tdd", "t"),
      doc("pl", "plan", "l"),
      doc("ip", "integration-plan", "t"),
    ])[0];
    expect(stages(done, 1)[5].state).toBe("ok");
    // one more component of the TDD has no low-level TDD yet, so no plan
    expect(stages(done, 2)[5].state).toBe("work");
  });

  // Intent (spec "The project page"): the integration plan is a plan of the project too.
  it("says the plan stage is done only when the integration plan is ratified too", () => {
    const docs = [
      doc("p", "prd", null),
      doc("f", "frd", "p"),
      doc("t", "tdd", "f"),
      doc("l", "low-level-tdd", "t"),
      doc("pl", "plan", "l"),
    ];
    const none = stages(projects(docs)[0], 1)[5];
    expect(`${none.state} ${none.text}`).toBe(
      "work 1 of 1, 1 ratified; integration plan not written",
    );
    const draft = stages(
      projects([...docs, doc("ip", "integration-plan", "t", "draft")])[0],
      1,
    )[5];
    expect(`${draft.state} ${draft.text}`).toBe(
      "work 1 of 1, 1 ratified; integration plan draft",
    );
    const done = projects([...docs, doc("ip", "integration-plan", "t")])[0];
    expect(stages(done, 1)[5].state).toBe("ok");
    // the project page lists the integration plan under the Plans step
    expect(laterStages(done, 1)[1].docs.map((d) => d.id)).toEqual(["pl", "ip"]);
  });

  it("finds the plan of a low-level TDD", () => {
    expect(planOf(withPlans, "l2")?.id).toBe("pl2");
    expect(planOf(projects(DOCS)[0], "l2")).toBeUndefined();
  });
});
