import { describe, expect, it } from "vitest";
import type { Choice } from "./applies";
import { currentChoice, scopeProblem } from "./scopeChange";

const scopes = [
  { id: "s1", kind: "system" as const, name: "api", confirmed: true },
  { id: "m1", kind: "module" as const, name: "worker", confirmed: true },
];

const c = (
  applies: string[],
  readers: Choice["readers"] = ["design", "code"],
): Choice => ({ applies, readers });

describe("scopeChange", () => {
  it("stops on nothing selected", () =>
    expect(scopeProblem(c([]), c(["s1"]))).toBe(
      "Select Everything, or at least one system or module.",
    ));
  it("stops on the same set, in any order", () =>
    expect(scopeProblem(c(["m1", "s1"]), c(["s1", "m1"]))).toBe(
      "The decision applies to this now.",
    ));
  it("lets a different set pass", () =>
    expect(scopeProblem(c(["s1"]), c(["s1", "m1"]))).toBeNull());
  it("lets a change of only the readers pass, but not no reader", () => {
    expect(scopeProblem(c(["s1"], ["design"]), c(["s1"]))).toBeNull();
    expect(scopeProblem(c(["s1"], []), c(["s1"]))).toBe("Select who reads it.");
  });
  const removed = {
    applies: [{ id: "gone" }, { id: "s1" }],
    readers: ["code" as const],
  };
  it("starts with the entries that can be selected, and the readers", () =>
    expect(currentChoice(removed, scopes)).toEqual(c(["s1"], ["code"])));
  it("stops when the only change is unchecking the one selectable entry of a decision with a removed module", () => {
    const current = currentChoice(removed, scopes);
    expect(scopeProblem(current, current)).toBe(
      "The decision applies to this now.",
    );
    expect(scopeProblem({ ...current, applies: [] }, current)).toBe(
      "Select Everything, or at least one system or module.",
    );
  });
});
