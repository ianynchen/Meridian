import { describe, expect, it } from "vitest";
import { BOTH } from "./applies";
import type { Domain } from "./domains";
import type { components } from "./generated/api";
import { appliesTo, body, type FormState, initial, problem } from "./promotion";

type W = components["schemas"]["WaitingOut"];
type Scope = components["schemas"]["ScopeEntryOut"];
type Target = components["schemas"]["RelationTargetOut"];

const domains: Domain[] = [
  { name: "auth", definition: "", active: false, decisions: 0 },
  { name: "software", definition: "", active: true, decisions: 0 },
  { name: "web", definition: "", active: true, decisions: 0 },
];
const api: Scope = { id: "s1", kind: "system", name: "api", confirmed: true };
const worker: Scope = {
  id: "m1",
  kind: "module",
  name: "worker",
  confirmed: true,
};
const store: Scope = {
  id: "m2",
  kind: "module",
  name: "Store",
  confirmed: false,
};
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
  waits_for_design: false,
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
            readers: ["design"],
          },
        },
      }),
      domains,
    );
    expect(s).toEqual({
      applies: ["s1", "m1"],
      readers: ["design", "code"],
      domain: "web",
      relation: "replaces",
      target: "t1",
      part: "",
    });
  });

  it("leaves an unconfirmed module out of the checked ids", () => {
    const s = initial(
      w({
        proposal: {
          applies: [api, store],
          relation: "new",
          part: null,
          target: null,
        },
      }),
      domains,
    );
    expect(s.applies).toEqual(["s1"]);
  });

  it("checks nothing and is new without a proposal; an inactive domain gives way", () => {
    expect(initial(w({ domain: "auth" }), domains)).toEqual({
      applies: [],
      readers: ["design", "code"],
      domain: "software",
      relation: "new",
      target: null,
      part: "",
    });
  });
});

const ok0: FormState = {
  applies: ["s1"],
  readers: ["design", "code"],
  domain: "web",
  relation: "new",
  target: null,
  part: "",
};
const t1: Target = {
  decision_id: "t1",
  outcome: "x",
  scenario: "",
  domain: "web",
  applies: [],
  readers: ["design", "code"],
};

describe("appliesTo", () => {
  it("lists the names, or says nothing yet", () => {
    expect(appliesTo([api, worker], BOTH)).toBe("applies to api, worker");
    expect(appliesTo([], BOTH)).toBe("applies to nothing yet");
  });

  it("adds the reader when there is only one", () => {
    expect(appliesTo([api], ["design"])).toBe("applies to api · design only");
    expect(appliesTo([api], ["design", "code"])).toBe("applies to api");
  });

  it("says that an unconfirmed module waits for confirmation in Systems", () => {
    expect(appliesTo([api, store], BOTH)).toBe(
      "applies to api, Store (waits for confirmation in Systems)",
    );
  });
});

describe("problem", () => {
  it("stops a relation while the targets are not loaded or the target is not in them", () => {
    const rel = { ...ok0, relation: "replaces" as const, target: "t1" };
    const text = "Select the decision that this one relates to.";
    expect(problem(rel, null)).toBe(text);
    expect(problem(rel, [])).toBe(text);
    expect(problem(rel, [t1])).toBeNull();
    expect(problem({ ...rel, relation: "new" }, null)).toBeNull();
  });

  const ok = ok0;
  it("is null for a complete state", () => {
    expect(problem(ok, null)).toBeNull();
    expect(
      problem({ ...ok, relation: "replaces", target: "t1" }, [t1]),
    ).toBeNull();
  });
  it("names the first thing that is missing", () => {
    expect(problem({ ...ok, applies: [] }, null)).toBe(
      "Select Everything, or at least one system or module.",
    );
    expect(problem({ ...ok, readers: [] }, null)).toBe("Select who reads it.");
    expect(problem({ ...ok, relation: "supplements" }, [t1])).toBe(
      "Select the decision that this one relates to.",
    );
    expect(
      problem(
        {
          ...ok,
          relation: "partially_replaces",
          target: "t1",
          part: " ",
        },
        [t1],
      ),
    ).toBe("Name the part that is replaced.");
  });
});

describe("body", () => {
  it("splits the ids by kind and sends no target or part for new", () => {
    expect(
      body(
        {
          ...ok0,
          applies: ["s1", "m1"],
          readers: ["code"],
          domain: "web",
          relation: "new",
          target: "t1",
          part: "x",
        },
        [api, worker],
      ),
    ).toEqual({
      everything: false,
      systems: ["s1"],
      modules: ["m1"],
      readers: ["code"],
      domain: "web",
      relation: "new",
      target: null,
      part: null,
    });
  });
  it("sends the trimmed part only for partially_replaces", () => {
    const s = {
      ...ok0,
      target: "t1",
      part: " the retry count ",
    };
    expect(body({ ...s, relation: "partially_replaces" }, [api]).part).toBe(
      "the retry count",
    );
    expect(body({ ...s, relation: "replaces" }, [api]).part).toBeNull();
  });
});
