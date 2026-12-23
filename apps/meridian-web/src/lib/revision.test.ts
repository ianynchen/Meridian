import { describe, expect, it } from "vitest";
import {
  type OldDecision,
  type RevisionState,
  revisionBody,
  revisionProblem,
  startRevision,
  withRelation,
} from "./revision";

const old: OldDecision = {
  outcome: "Retry 3 times.",
  scenario: "A call fails.",
  reasoning: "One rule.",
  domain: "web",
  applies: ["s1"],
  readers: ["design", "code"],
};
const domains = [
  { name: "architecture", definition: "", active: true, decisions: 0 },
  { name: "web", definition: "", active: true, decisions: 0 },
];
const scopes = [
  { id: "s1", kind: "system" as const, name: "api", confirmed: true },
  { id: "m1", kind: "module" as const, name: "worker", confirmed: true },
];
const start = startRevision(old, domains);
const s = (over: Partial<RevisionState> = {}) => ({ ...start, ...over });

describe("startRevision", () => {
  it("replaces, with the text, the scope, the readers and the domain of the old decision", () =>
    expect(start).toEqual({ ...old, relation: "replaces", part: "" }));
  it("takes the first active domain when the old one is not active", () =>
    expect(startRevision({ ...old, domain: "gone" }, domains).domain).toBe(
      "architecture",
    ));
});

describe("withRelation", () => {
  const empty = { outcome: "", scenario: "", reasoning: "" };
  const texts = {
    outcome: old.outcome,
    scenario: old.scenario,
    reasoning: old.reasoning,
  };
  it("empties the three texts for a part or a supplement, and fills them again", () => {
    for (const relation of ["partially_replaces", "supplements"] as const) {
      const other = withRelation(start, relation, old);
      expect(other).toEqual(s({ ...empty, relation }));
      expect(withRelation(other, "replaces", old)).toEqual(s(texts));
    }
  });
  it("keeps all the texts when the person edited one", () => {
    const edited = s({ outcome: "Retry 5 times." });
    expect(withRelation(edited, "supplements", old)).toEqual({
      ...edited,
      relation: "supplements",
    });
    const written = s({
      ...empty,
      relation: "supplements",
      outcome: "Not in a transaction.",
    });
    expect(withRelation(written, "replaces", old)).toEqual({
      ...written,
      relation: "replaces",
    });
  });
  it("keeps the texts between a part and a supplement, and the other fields always", () => {
    const now = s({
      ...empty,
      relation: "partially_replaces",
      part: "the count",
      applies: ["m1"],
      domain: "architecture",
    });
    expect(withRelation(now, "supplements", old)).toEqual({
      ...now,
      relation: "supplements",
    });
  });
});

describe("revisionProblem", () => {
  it("stops while a text is blank", () => {
    for (const key of ["outcome", "scenario", "reasoning"] as const)
      expect(revisionProblem(s({ [key]: " \n" }), old)).toBe(
        "Write the decision, its context and its reasoning.",
      );
  });
  it("stops a partial replacement with no part", () => {
    const relation = "partially_replaces" as const;
    expect(revisionProblem(s({ relation, part: " " }), old)).toBe(
      "Name the part that this decision replaces.",
    );
    expect(revisionProblem(s({ relation, part: "x" }), old)).toBeNull();
  });
  it("stops with nothing selected", () =>
    expect(revisionProblem(s({ applies: [] }), old)).toBe(
      "Select Everything, or at least one system or module.",
    ));
  it("stops with no reader", () =>
    expect(revisionProblem(s({ readers: [] }), old)).toBe(
      "Select who reads it.",
    ));
  it("stops a replacement that says the same", () => {
    expect(revisionProblem(start, old)).toBe("The text is the same as now.");
    expect(revisionProblem(s({ outcome: "Retry 3 times. " }), old)).toBe(
      "The text is the same as now.",
    );
  });
  it("lets a new text, scope, reader or domain pass, and the same text as a supplement", () => {
    const changes: Partial<RevisionState>[] = [
      { outcome: "Retry 5 times." },
      { applies: ["m1"] },
      { applies: ["s1", "m1"] },
      { readers: ["code"] },
      { domain: "architecture" },
      { relation: "supplements" },
    ];
    for (const over of changes)
      expect(revisionProblem(s(over), old)).toBeNull();
  });
});

describe("revisionBody", () => {
  it("splits the scope and sends the part only of a partial replacement", () => {
    const now = s({ applies: ["m1", "s1"], part: " the count " });
    expect(revisionBody(now, scopes)).toEqual({
      outcome: old.outcome,
      scenario: old.scenario,
      reasoning: old.reasoning,
      relation: "replaces",
      part: null,
      everything: false,
      systems: ["s1"],
      modules: ["m1"],
      readers: ["design", "code"],
      domain: "web",
    });
    expect(
      revisionBody({ ...now, relation: "partially_replaces" }, scopes).part,
    ).toBe("the count");
  });
});
