import { describe, expect, it } from "vitest";
import { type Box, boxState, cycleText, layout, leadText } from "./depmap";

const trial = [
  { id: "A", step: 2 },
  { id: "B", step: 1 },
  { id: "C", step: 1 },
  { id: "D", step: 3 },
];
const trialEdges: [string, string][] = [
  ["A", "B"],
  ["D", "A"],
  ["D", "C"],
];

const columnOf = (boxes: Box[]) => {
  const xs = [...new Set(boxes.map((b) => b.x))].sort((a, b) => a - b);
  return (id: string) => xs.indexOf(boxes.find((b) => b.id === id)?.x ?? -1);
};

const overlap = (a: Box, b: Box) =>
  a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;

describe("layout", () => {
  it("puts each box in the column of its step", () => {
    const { boxes } = layout(trial, trialEdges, []);
    const col = columnOf(boxes);
    for (const c of trial) expect(col(c.id)).toBe((c.step ?? 0) - 1);
  });

  it("keeps the given order in a column", () => {
    const { boxes } = layout(trial, trialEdges, []);
    const y = (id: string) => boxes.find((b) => b.id === id)?.y ?? -1;
    expect(y("B")).toBeLessThan(y("C"));
  });

  it("draws an arrow from the needed box to the needer box", () => {
    const { arrows } = layout(trial, trialEdges, []);
    expect(arrows.map((a) => [a.from, a.to])).toEqual([
      ["B", "A"],
      ["A", "D"],
      ["C", "D"],
    ]);
    expect(arrows.every((a) => a.d.startsWith("M") && !a.cycle)).toBe(true);
  });

  it("runs an arrow past a column in a gap between the rows, never under a box", () => {
    const comps = [
      { id: "A", step: 1 },
      { id: "B", step: 1 },
      { id: "M", step: 2 },
      { id: "N", step: 3 },
    ];
    const edges: [string, string][] = [
      ["N", "A"],
      ["N", "M"],
      ["M", "A"],
    ];
    const { boxes, arrows, height } = layout(comps, edges, []);
    const long = arrows.find((a) => a.from === "A" && a.to === "N");
    const run = long?.d.match(/L (-?[\d.]+) (-?[\d.]+)/);
    expect(run).toBeTruthy();
    const y = Number(run?.[2]);
    expect(y).toBeLessThanOrEqual(height);
    for (const b of boxes) expect(y > b.y && y < b.y + b.h).toBe(false);
  });

  it("ends each arrow into one box at its own point", () => {
    const comps = [
      { id: "A", step: 1 },
      { id: "B", step: 1 },
      { id: "C", step: 2 },
    ];
    const edges: [string, string][] = [
      ["C", "A"],
      ["C", "B"],
    ];
    const ends = layout(comps, edges, []).arrows.map((a) =>
      a.d.split(/[ ,]+/).slice(-2).join(" "),
    );
    expect(new Set(ends).size).toBe(2);
  });

  it("orders an arrow's end on a box by where it comes from, a lane or a box", () => {
    const comps = [
      { id: "A", step: 1 },
      { id: "B", step: 1 },
      { id: "L", step: 1 },
      { id: "T", step: 3 },
      { id: "D", step: 2 },
      { id: "E", step: 2 },
    ];
    // L (row 2) runs in the gap under row 0; E (row 1 of step 2) comes in straight, lower.
    const edges: [string, string][] = [
      ["T", "L"],
      ["T", "E"],
    ];
    const { arrows } = layout(comps, edges, []);
    const endY = (from: string) =>
      Number(
        arrows
          .find((a) => a.from === from)
          ?.d.split(/[ ,]+/)
          .at(-1),
      );
    expect(endY("L")).toBeLessThan(endY("E"));
  });

  it("gives the boxes in the order of the columns, then the rows", () => {
    const { boxes } = layout(trial, trialEdges, []);
    expect(boxes.map((b) => b.id)).toEqual(["B", "C", "A", "D"]);
  });

  it("keeps the arrows of a cycle inside the size, in the last column too", () => {
    const comps = [
      { id: "S", step: 1 },
      { id: "R", step: 2 },
      { id: "X", step: null },
      { id: "Y", step: null },
      { id: "Z", step: null },
    ];
    const edges: [string, string][] = [
      ["X", "Y"],
      ["Y", "Z"],
      ["Z", "X"],
      ["X", "S"],
      ["R", "S"],
    ];
    const { arrows, width, height } = layout(comps, edges, [["X", "Y", "Z"]]);
    expect(arrows.filter((a) => a.cycle)).toHaveLength(3);
    for (const a of arrows) {
      const n = a.d.match(/-?[\d.]+/g)?.map(Number) ?? [];
      for (let i = 0; i < n.length; i += 2) {
        expect(n[i]).toBeGreaterThanOrEqual(0);
        expect(n[i]).toBeLessThanOrEqual(width);
        expect(n[i + 1]).toBeGreaterThanOrEqual(0);
        expect(n[i + 1]).toBeLessThanOrEqual(height);
      }
    }
  });

  it("lays out 15 components in 6 steps with no overlap, inside the size", () => {
    const many = Array.from({ length: 15 }, (_, i) => ({
      id: `C${i}`,
      step: (i % 6) + 1,
    }));
    const { boxes, width, height } = layout(many, [], []);
    expect(boxes).toHaveLength(15);
    for (const [i, a] of boxes.entries()) {
      expect(a.x).toBeGreaterThanOrEqual(0);
      expect(a.y).toBeGreaterThanOrEqual(0);
      expect(a.x + a.w).toBeLessThanOrEqual(width);
      expect(a.y + a.h).toBeLessThanOrEqual(height);
      for (const b of boxes.slice(i + 1)) expect(overlap(a, b)).toBe(false);
    }
  });

  it("gives a component with no step a box in a last column, and marks the cycle", () => {
    const comps = [
      { id: "S", step: 1 },
      { id: "X", step: null },
      { id: "Y", step: null },
    ];
    const edges: [string, string][] = [
      ["X", "Y"],
      ["Y", "X"],
      ["X", "S"],
    ];
    const { boxes, arrows, width } = layout(comps, edges, [["X", "Y"]]);
    const col = columnOf(boxes);
    expect(col("X")).toBe(1);
    expect(col("Y")).toBe(1);
    for (const b of boxes) expect(b.x + b.w).toBeLessThanOrEqual(width);
    const cycle = (from: string, to: string) =>
      arrows.find((a) => a.from === from && a.to === to)?.cycle;
    expect(cycle("Y", "X")).toBe(true);
    expect(cycle("X", "Y")).toBe(true);
    expect(cycle("S", "X")).toBe(false);
  });
});

const part = (step: number | null, low: boolean, plan: string | null) => ({
  step,
  low_level_id: low ? "l" : null,
  plan_id: plan ? "p" : null,
  plan_state: plan,
});

describe("boxState", () => {
  it("names the one state of a component in words and its colour", () => {
    expect(boxState(part(1, false, null))).toEqual({
      kind: "none",
      text: "no low-level TDD",
    });
    expect(boxState(part(1, true, null))).toEqual({
      kind: "none",
      text: "no plan",
    });
    expect(boxState(part(1, true, "draft"))).toEqual({
      kind: "work",
      text: "plan draft",
    });
    expect(boxState(part(1, true, "ratified"))).toEqual({
      kind: "ok",
      text: "plan ratified",
    });
  });
});

describe("leadText", () => {
  it("counts the components, the steps and the plans", () => {
    expect(
      leadText([
        part(1, false, null),
        part(1, true, "draft"),
        part(2, true, "ratified"),
        part(3, true, "draft"),
        part(null, true, null),
      ]),
    ).toBe(
      "5 components in 3 build steps. 3 plans: 1 ratified, 2 draft. An arrow goes from a component to the ones that need it.",
    );
  });
  it("says one step and one plan in the singular", () => {
    expect(leadText([part(1, true, "ratified")])).toBe(
      "1 component in 1 build step. 1 plan: 1 ratified, 0 draft. An arrow goes from a component to the ones that need it.",
    );
  });
});

describe("cycleText", () => {
  it("names the components of a cycle back to the first", () => {
    expect(cycleText(["Draft runner", "Meridian API"])).toBe(
      "Cycle: Draft runner → Meridian API → Draft runner. Fix it in the TDD.",
    );
  });
  it("names a longer cycle in its order", () => {
    expect(cycleText(["A", "B", "C"])).toBe(
      "Cycle: A → B → C → A. Fix it in the TDD.",
    );
  });
});
