import { describe, expect, it } from "vitest";
import { comparison } from "./comparison";

const choice = { field: "state", rejected: "rejected" };
const fields = ["summary", "components", "state"];
const block = (label: string, f: Record<string, string | string[]> | null) => ({
  label,
  fields: f,
});

describe("comparison", () => {
  it("puts rejected options last, keeping item order otherwise", () => {
    const r = comparison(
      fields,
      [
        block("A", { state: "rejected" }),
        block("B", { state: "chosen" }),
        block("C", { state: "candidate" }),
      ],
      choice,
    );
    expect(r.columns).toEqual([
      { label: "B", rejected: false },
      { label: "C", rejected: false },
      { label: "A", rejected: true },
    ]);
  });

  it("has one row per declared field, in order, cells in column order", () => {
    const r = comparison(
      fields,
      [
        block("A", { summary: "a", state: "rejected" }),
        block("B", { summary: "b", state: "chosen" }),
      ],
      choice,
    );
    expect(r.rows.map((x) => x.field)).toEqual(fields);
    expect(r.rows[0].cells).toEqual(["b", "a"]);
  });

  it("joins list values and shows a missing value as empty", () => {
    const r = comparison(
      fields,
      [block("A", { components: ["x", "y"], state: "candidate" })],
      choice,
    );
    expect(r.rows[1].cells).toEqual(["x, y"]);
    expect(r.rows[0].cells).toEqual([""]);
  });
});
