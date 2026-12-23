import { describe, expect, it } from "vitest";
import type { components } from "./generated/api";
import {
  approveBody,
  formState,
  groupRows,
  nextId,
  passLine,
  proposalLine,
  startChoice,
  startDomain,
  withoutRow,
} from "./unpinned";

type Row = components["schemas"]["UnpinnedRowOut"];
type Pass = components["schemas"]["PassStateOut"];

const entry = (name: string, kind: "system" | "module" = "system") => ({
  id: `id-${name}`,
  kind,
  name,
  confirmed: true,
});
const row = (
  id: string,
  names: string[] | null,
  domain = "architecture",
): Row => ({
  decision_id: id,
  outcome: `Outcome ${id}`,
  scenario: "",
  domain: "web",
  source: `meridian:${id}`,
  hints: [],
  proposal:
    names === null
      ? null
      : {
          applies: names.map((n) => entry(n)),
          domain,
          proposed_domain: null,
          domain_open: false,
          reason: "Because.",
        },
});

describe("groupRows", () => {
  it("groups by the set of names, the largest first, then No proposal, then Not read yet", () => {
    const g = groupRows([
      row("a", null),
      row("b", []),
      row("c", ["Binnacle"]),
      row("d", ["Portolan"]),
      row("e", ["Portolan"]),
      row("f", ["Portolan", "Binnacle"]),
      row("g", ["Binnacle", "Portolan"]),
      row("h", ["Portolan"]),
    ]);
    expect(g.map((x) => [x.heading, x.count])).toEqual([
      ["Proposed: applies to Portolan", "3 decisions"],
      ["Proposed: applies to Binnacle, Portolan", "2 decisions"],
      ["Proposed: applies to Binnacle", "1 decision"],
      ["No proposal", "1 decision"],
      ["Not read yet", "1 decision"],
    ]);
    expect(g[0]?.rows.map((r) => r.decision_id)).toEqual(["d", "e", "h"]);
  });
  it("gives no group for no rows", () => expect(groupRows([])).toEqual([]));
});

describe("texts", () => {
  it("proposalLine", () =>
    expect(proposalLine(row("a", ["x"]).proposal!)).toBe(
      'Proposed: domain architecture. "Because."',
    ));
  it("passLine: the button, the running line, nothing", () => {
    const p = (state: Pass["state"], left: number): Pass => ({
      state,
      left,
      error: null,
    });
    expect(passLine(p("idle", 41))).toBe("Propose for 41 decisions");
    expect(passLine(p("idle", 1))).toBe("Propose for 1 decision");
    expect(passLine(p("idle", 0))).toBeNull();
    expect(passLine(p("running", 41))).toBe("The agent reads the decisions…");
  });
});

describe("approveBody", () => {
  it("sends systems, modules, both readers and the domain of the proposal", () => {
    const r = row("a", ["api"], "security");
    r.proposal?.applies.push(entry("worker", "module"));
    expect(approveBody(r.proposal!)).toEqual({
      everything: false,
      systems: ["id-api"],
      modules: ["id-worker"],
      readers: ["design", "code"],
      domain: "security",
    });
  });
});

describe("startChoice", () => {
  it("selects what the proposal names, or nothing, and both readers", () => {
    const readers = ["design", "code"];
    expect(startChoice(row("a", ["api"]).proposal)).toEqual({
      applies: ["id-api"],
      readers,
    });
    expect(startChoice(null)).toEqual({ applies: [], readers });
  });
});

describe("list edits", () => {
  const rows = [row("a", ["x"]), row("b", null), row("c", ["y"])];
  it("withoutRow drops one row", () =>
    expect(withoutRow(rows, "b").map((r) => r.decision_id)).toEqual([
      "a",
      "c",
    ]));
  it("nextId is the next row in the shown order, else the one before, else null", () => {
    expect(nextId(rows, "a")).toBe("c");
    expect(nextId(rows, "c")).toBe("b");
    expect(nextId(rows, "b")).toBe("c");
    expect(nextId([row("a", ["x"])], "a")).toBeNull();
  });
});

describe("formState", () => {
  const rows = () => [row("a", ["x"]), row("b", null)];
  it("finds the open row in the current rows, also after a refresh", () => {
    const before = rows();
    const after = rows(); // a poll gives new objects with the same ids
    expect(formState(before, "a", null, false).open).toBe(before[0]);
    const s = formState(after, "a", null, false);
    expect(s.open).toBe(after[0]);
    expect(s.off).toBe(true);
  });
  it("closes when the row is gone: nothing open, buttons on", () => {
    const s = formState([row("b", null)], "a", null, false);
    expect(s.open).toBeNull();
    expect(s.off).toBe(false);
  });
  it("is off while busy, on with nothing open", () => {
    expect(formState(rows(), null, null, true).off).toBe(true);
    expect(formState(rows(), null, null, false).off).toBe(false);
  });
  it("puts a refusal in the form of the open row, else at its row", () => {
    const f = { id: "a", text: "No." };
    const open = formState(rows(), "a", f, false);
    expect(open.formError).toBe("No.");
    expect(open.rowError("a")).toBe("");
    const shut = formState(rows(), null, f, false);
    expect(shut.formError).toBe("");
    expect(shut.rowError("a")).toBe("No.");
    expect(shut.rowError("b")).toBe("");
  });
});

describe("startDomain", () => {
  const active = ["architecture", "web", "platform"];
  it("a proposal with a settled domain gives that domain", () =>
    expect(startDomain(row("a", ["x"], "platform"), active)).toBe("platform"));
  it("a proposal whose domain is open gives the decision's own domain", () => {
    const r = row("a", ["x"], "billing");
    if (r.proposal) r.proposal.domain_open = true;
    expect(startDomain(r, active)).toBe("web");
  });
  it("a row with no proposal gives the decision's own domain", () =>
    expect(startDomain(row("a", null), active)).toBe("web"));
  it("an own domain that is not active gives the first active domain", () =>
    expect(startDomain(row("a", null), ["platform", "architecture"])).toBe(
      "platform",
    ));
  it("no active domain gives none", () =>
    expect(startDomain(row("a", null), [])).toBe(""));
});
