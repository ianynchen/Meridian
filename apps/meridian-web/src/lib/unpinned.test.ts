import { describe, expect, it } from "vitest";
import type { components } from "./generated/api";
import {
  approveBody,
  groupRows,
  nextId,
  passLine,
  proposalLine,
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
    expect(passLine(p("idle", 0))).toBeNull();
    expect(passLine(p("running", 41))).toBe("The agent reads the decisions…");
  });
});

describe("approveBody", () => {
  it("sends systems, modules and the domain of the proposal", () => {
    const r = row("a", ["api"], "security");
    r.proposal?.applies.push(entry("worker", "module"));
    expect(approveBody(r.proposal!)).toEqual({
      systems: ["id-api"],
      modules: ["id-worker"],
      domain: "security",
    });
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
