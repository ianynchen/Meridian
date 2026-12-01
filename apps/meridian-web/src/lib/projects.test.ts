import { describe, expect, it } from "vitest";
import {
  componentsOf,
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
      "Plans: nb not built",
      "Work orders: nb not built",
    ]);
    expect(stages(first, null)[4].text).toBe("2 started, 1 ratified");
    expect(
      stages(second, null)
        .slice(1, 5)
        .map((s) => s.state),
    ).toEqual(["work", "none", "none", "none"]);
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
