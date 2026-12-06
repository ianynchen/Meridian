import { describe, expect, it } from "vitest";
import {
  needLine,
  operationsText,
  workOrderParts,
  workOrderRange,
} from "./needs";

const need = {
  component: "COMP-PRI-07",
  component_name: "Meridian store",
  work_orders: [],
  operations: ["CON-PRI-06.read_run", "CON-PRI-06.save_markdown"],
  gap: "no low-level TDD",
  plan_id: null,
  plan_state: null,
};

describe("workOrderRange", () => {
  it("names a consecutive run by its first id and the last number", () => {
    expect(
      workOrderRange(["WO-PRI5-01", "WO-PRI5-02", "WO-PRI5-03", "WO-PRI5-04"]),
    ).toBe("WO-PRI5-01 to 04");
  });
  it("lists ids with a gap between them", () => {
    expect(workOrderRange(["WO-PRI4-01", "WO-PRI4-03"])).toBe(
      "WO-PRI4-01, WO-PRI4-03",
    );
  });
  it("shortens only a run of three or more", () => {
    expect(
      workOrderRange([
        "WO-PRI5-01",
        "WO-PRI5-02",
        "WO-PRI5-03",
        "WO-PRI5-12",
        "WO-PRI5-13",
      ]),
    ).toBe("WO-PRI5-01 to 03, WO-PRI5-12, WO-PRI5-13");
  });
  it("names one work order by its id", () => {
    expect(workOrderRange(["WO-PRI4-01"])).toBe("WO-PRI4-01");
  });
});

describe("workOrderParts", () => {
  it("gives the short end of a run its full id as a label (a screen reader says it)", () => {
    expect(
      workOrderParts(["WO-PRI5-01", "WO-PRI5-02", "WO-PRI5-03", "WO-PRI5-04"]),
    ).toEqual([
      { text: "WO-PRI5-01", id: "WO-PRI5-01" },
      { text: " to " },
      { text: "04", id: "WO-PRI5-04", label: "WO-PRI5-04" },
    ]);
  });
});

describe("operationsText", () => {
  it("puts the operations under their contract", () => {
    expect(
      operationsText([
        "CON-PRI-05.append_part",
        "CON-PRI-05.compute_gaps",
        "CON-PRI-04.convert",
      ]),
    ).toBe("CON-PRI-05: append_part, compute_gaps; CON-PRI-04: convert");
  });
});

describe("needLine", () => {
  it("reads the gap words after the component", () => {
    expect(needLine(need)).toBe("Meridian store — no low-level TDD");
  });
  it("names the operations when the provider is not known", () => {
    expect(
      needLine({
        ...need,
        component: "",
        component_name: "",
        operations: ["CON-PRI-07.set_marks"],
        gap: "provider not known: set it in the TDD",
      }),
    ).toBe("CON-PRI-07: set_marks — provider not known: set it in the TDD");
  });
  it("names the work orders when there is no gap", () => {
    expect(
      needLine({
        ...need,
        component_name: "Converter adapter",
        work_orders: ["WO-PRI4-01", "WO-PRI4-03"],
        gap: null,
      }),
    ).toBe("Converter adapter — WO-PRI4-01, WO-PRI4-03");
  });
});
