import { describe, expect, it } from "vitest";
import {
  BOTH,
  type Choice,
  choiceBody,
  choiceProblem,
  sameChoice,
  scopeText,
  toggled,
} from "./applies";

const scopes = [
  { id: "e", kind: "everything" as const, name: "everything", confirmed: true },
  { id: "s1", kind: "system" as const, name: "Shop", confirmed: true },
  { id: "m1", kind: "module" as const, name: "api", confirmed: true },
];
const c = (applies: string[], readers = BOTH): Choice => ({ applies, readers });

describe("toggled", () => {
  it("adds and removes a system or a module, and keeps the readers", () => {
    expect(toggled(c(["s1"], ["code"]), scopes, "m1", true)).toEqual(
      c(["s1", "m1"], ["code"]),
    );
    expect(toggled(c(["s1", "m1"]), scopes, "s1", false)).toEqual(c(["m1"]));
  });
  it("Everything takes the others out; cleared, nothing is selected", () => {
    const all = toggled(c(["s1", "m1"]), scopes, "e", true);
    expect(all.applies).toEqual(["e"]);
    expect(toggled(all, scopes, "e", false).applies).toEqual([]);
  });
});

describe("choiceProblem", () => {
  it("names what is missing, Applies to first", () => {
    const applies = "Select Everything, or at least one system or module.";
    expect(choiceProblem(c([], []))).toBe(applies);
    expect(choiceProblem(c([]))).toBe(applies);
    expect(choiceProblem(c(["e"], []))).toBe("Select who reads it.");
    expect(choiceProblem(c(["e"]))).toBeNull();
  });
});

describe("sameChoice", () => {
  it("compares the two sets, in any order", () => {
    expect(
      sameChoice(c(["s1", "m1"]), c(["m1", "s1"], ["code", "design"])),
    ).toBe(true);
    expect(sameChoice(c(["s1"]), c(["s1", "m1"]))).toBe(false);
    expect(sameChoice(c(["s1"]), c(["m1"]))).toBe(false);
    expect(sameChoice(c(["s1"]), c(["s1"], ["design"]))).toBe(false);
  });
});

describe("choiceBody", () => {
  it("splits the ids by kind", () =>
    expect(choiceBody(c(["m1", "s1"], ["code"]), scopes)).toEqual({
      everything: false,
      systems: ["s1"],
      modules: ["m1"],
      readers: ["code"],
    }));
  it("sends no system and no module with Everything", () =>
    expect(choiceBody(c(["e"]), scopes)).toEqual({
      everything: true,
      systems: [],
      modules: [],
      readers: ["design", "code"],
    }));
});

describe("scopeText", () => {
  it("names the scope, and the reader when there is only one", () => {
    expect(scopeText([{ name: "Shop" }, { name: "api" }], BOTH)).toBe(
      "Shop, api",
    );
    expect(scopeText([{ name: "everything" }], ["design"])).toBe(
      "everything · design only",
    );
    expect(scopeText([{ name: "api" }], ["code"])).toBe("api · code only");
    expect(scopeText([], BOTH)).toBe("not pinned");
  });
});
