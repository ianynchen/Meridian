import { describe, expect, it } from "vitest";
import { activeDomains, canApprove, proposalCount } from "./domains";

describe("proposalCount", () => {
  it("is the number of open proposals", () => {
    expect(proposalCount({ domains: [], proposals: [{}, {}] as never })).toBe(
      2,
    );
    expect(proposalCount({ domains: [], proposals: [] })).toBe(0);
  });
});

describe("canApprove", () => {
  it("accepts a name of the permanent form and a definition", () => {
    expect(canApprove("billing", "Money and invoices.")).toBe(true);
    expect(canApprove("a", "x")).toBe(true);
    expect(canApprove("web-ui-2", "x")).toBe(true);
    expect(canApprove("a".repeat(40), "x")).toBe(true);
  });

  it("refuses a name outside the form", () => {
    for (const bad of [
      "",
      "Billing",
      "1st",
      "-a",
      "a_b",
      "a b",
      "a".repeat(41),
    ])
      expect(canApprove(bad, "x")).toBe(false);
  });

  it("refuses a definition that is empty after trim", () => {
    expect(canApprove("billing", "  \n ")).toBe(false);
  });
});

describe("activeDomains", () => {
  it("keeps the active domains only", () => {
    const d = (name: string, active: boolean) =>
      ({ name, definition: "", active, decisions: 0 }) as const;
    expect(
      activeDomains({
        domains: [d("a", true), d("b", false)],
        proposals: [],
      }).map((x) => x.name),
    ).toEqual(["a"]);
  });
});
