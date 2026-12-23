import { describe, expect, it } from "vitest";
import type { Domain } from "./domains";
import type { components } from "./generated/api";
import {
  newDecisionBody,
  newDecisionProblem,
  startNewDecision,
} from "./newDecision";
import type { Statement } from "./revision";

type Scope = components["schemas"]["ScopeEntryOut"];

const domain = (name: string): Domain => ({
  name,
  definition: "",
  active: true,
  decisions: 0,
});
const scopes: Scope[] = [
  { id: "e", kind: "everything", name: "everything", confirmed: true },
  { id: "s1", kind: "system", name: "api", confirmed: true },
  { id: "m1", kind: "module", name: "worker", confirmed: true },
];
const s = (over: Partial<Statement> = {}): Statement => ({
  outcome: "Write the test first.",
  scenario: "Code changes.",
  reasoning: "It proves the intent.",
  applies: ["e"],
  readers: ["design", "code"],
  domain: "web",
  ...over,
});

describe("startNewDecision", () => {
  it("has no text and nothing selected, both readers and the first domain", () =>
    expect(startNewDecision([domain("architecture"), domain("web")])).toEqual({
      outcome: "",
      scenario: "",
      reasoning: "",
      applies: [],
      readers: ["design", "code"],
      domain: "architecture",
    }));
  it("has no domain when none is active", () =>
    expect(startNewDecision([]).domain).toBe(""));
});

describe("newDecisionProblem", () => {
  const text = "Write the decision, its context and its reasoning.";
  it("is null for a complete decision", () =>
    expect(newDecisionProblem(s())).toBeNull());
  it("stops while one text is blank", () => {
    for (const key of ["outcome", "scenario", "reasoning"] as const)
      expect(newDecisionProblem(s({ [key]: " \n" }))).toBe(text);
  });
  it("names the texts first, then the choice, then the domain", () => {
    const none = { applies: [], readers: [], domain: "" };
    expect(newDecisionProblem(s({ ...none, outcome: "" }))).toBe(text);
    expect(newDecisionProblem(s(none))).toBe(
      "Select Everything, or at least one system or module.",
    );
    expect(newDecisionProblem(s({ ...none, applies: ["e"] }))).toBe(
      "Select who reads it.",
    );
    expect(newDecisionProblem(s({ domain: "" }))).toBe(
      "A decision needs an active domain.",
    );
  });
});

describe("newDecisionBody", () => {
  it("sends the trimmed texts, the choice split by kind and the domain", () =>
    expect(
      newDecisionBody(
        s({
          outcome: " A ",
          scenario: "B\n",
          reasoning: " C",
          applies: ["s1", "m1"],
          readers: ["code"],
        }),
        scopes,
      ),
    ).toEqual({
      outcome: "A",
      scenario: "B",
      reasoning: "C",
      everything: false,
      systems: ["s1"],
      modules: ["m1"],
      readers: ["code"],
      domain: "web",
    }));
  it("sends Everything with no system or module", () =>
    expect(newDecisionBody(s(), scopes)).toMatchObject({
      everything: true,
      systems: [],
      modules: [],
    }));
});
