import { describe, expect, it } from "vitest";
import type { Domain } from "./domains";
import type { components } from "./generated/api";
import { body, initial, problem } from "./promotion";

type W = components["schemas"]["WaitingOut"];
type Scope = components["schemas"]["ScopeEntryOut"];

const domains: Domain[] = [
  { name: "auth", definition: "", active: false, decisions: 0 },
  { name: "software", definition: "", active: true, decisions: 0 },
  { name: "web", definition: "", active: true, decisions: 0 },
];
const api: Scope = { id: "s1", kind: "system", name: "api" };
const worker: Scope = { id: "m1", kind: "module", name: "worker" };
const w = (over: Partial<W> = {}): W => ({
  decision_id: "d1",
  item: "D-1",
  outcome: "Retry 3 times",
  scenario: "",
  document_id: "doc",
  document: "TDD",
  domain: "web",
  proposed_domain: null,
  domain_open: false,
  proposal: null,
  ...over,
});

describe("initial", () => {
  it("checks the proposal", () => {
    const s = initial(
      w({
        proposal: {
          applies: [api, worker],
          relation: "replaces",
          part: null,
          target: {
            decision_id: "t1",
            outcome: "x",
            scenario: "",
            domain: "web",
            applies: [],
          },
        },
      }),
      domains,
    );
    expect(s).toEqual({
      applies: ["s1", "m1"],
      domain: "web",
      relation: "replaces",
      target: "t1",
      part: "",
    });
  });

  it("checks nothing and is new without a proposal; an inactive domain gives way", () => {
    expect(initial(w({ domain: "auth" }), domains)).toEqual({
      applies: [],
      domain: "software",
      relation: "new",
      target: null,
      part: "",
    });
  });
});

describe("problem", () => {
  const ok = {
    applies: ["s1"],
    domain: "web",
    relation: "new" as const,
    target: null,
    part: "",
  };
  it("is null for a complete state", () => {
    expect(problem(ok)).toBeNull();
    expect(problem({ ...ok, relation: "replaces", target: "t1" })).toBeNull();
  });
  it("names the first thing that is missing", () => {
    expect(problem({ ...ok, applies: [] })).toBe(
      "Select at least one system or module.",
    );
    expect(problem({ ...ok, relation: "supplements" })).toBe(
      "Select the decision that this one relates to.",
    );
    expect(
      problem({
        ...ok,
        relation: "partially_replaces",
        target: "t1",
        part: " ",
      }),
    ).toBe("Name the part that is replaced.");
  });
});

describe("body", () => {
  it("splits the ids by kind and sends no target or part for new", () => {
    expect(
      body(
        {
          applies: ["s1", "m1"],
          domain: "web",
          relation: "new",
          target: "t1",
          part: "x",
        },
        [api, worker],
      ),
    ).toEqual({
      systems: ["s1"],
      modules: ["m1"],
      domain: "web",
      relation: "new",
      target: null,
      part: null,
    });
  });
  it("sends the trimmed part only for partially_replaces", () => {
    const s = {
      applies: ["s1"],
      domain: "web",
      target: "t1",
      part: " the retry count ",
    };
    expect(body({ ...s, relation: "partially_replaces" }, [api]).part).toBe(
      "the retry count",
    );
    expect(body({ ...s, relation: "replaces" }, [api]).part).toBeNull();
  });
});
