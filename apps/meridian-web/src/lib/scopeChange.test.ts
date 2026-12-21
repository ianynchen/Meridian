import { describe, expect, it } from "vitest";
import { scopeBody, scopeProblem, selectable } from "./scopeChange";

const scopes = [
  { id: "s1", kind: "system" as const, name: "api", confirmed: true },
  { id: "m1", kind: "module" as const, name: "worker", confirmed: true },
];

describe("scopeChange", () => {
  it("splits the checked ids by kind", () =>
    expect(scopeBody(["m1", "s1"], scopes)).toEqual({
      systems: ["s1"],
      modules: ["m1"],
    }));
  it("stops on nothing selected", () =>
    expect(scopeProblem([], ["s1"])).toBe(
      "Select at least one system or module.",
    ));
  it("stops on the same set, in any order", () =>
    expect(scopeProblem(["m1", "s1"], ["s1", "m1"])).toBe(
      "The decision applies to this now.",
    ));
  it("lets a different set pass", () =>
    expect(scopeProblem(["s1"], ["s1", "m1"])).toBeNull());
  it("keeps only the ids that can be selected", () =>
    expect(selectable([{ id: "gone" }, { id: "s1" }], scopes)).toEqual(["s1"]));
  it("stops when the only change is unchecking the one selectable entry of a decision with a removed module", () => {
    const current = selectable([{ id: "gone" }, { id: "s1" }], scopes);
    expect(scopeProblem(current, current)).toBe(
      "The decision applies to this now.",
    );
    expect(scopeProblem([], current)).toBe(
      "Select at least one system or module.",
    );
  });
});
