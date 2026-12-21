import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ProposalItem } from "./ProposalItem";

const p = {
  id: "p1",
  name: "billing",
  definition: "Money and invoices.",
  reason: "No domain covers invoices.",
  decisions: [
    {
      decision_id: "d1",
      outcome: "Invoices are monthly",
      document: "Billing TDD",
    },
    { decision_id: "d2", outcome: "Tax is added", document: "Tax TDD" },
  ],
};
const html = (busy = false) =>
  renderToStaticMarkup(
    ProposalItem({ p, busy, onApprove: () => {}, onUse: () => {} }),
  );

describe("ProposalItem", () => {
  it("shows the name, definition, reason and the decisions it is proposed for", () => {
    const out = html();
    expect(out).toContain("<code>billing</code>");
    expect(out).toContain("Money and invoices.");
    expect(out).toContain(
      "Why no registered domain fits: No domain covers invoices.",
    );
    expect(out).toContain("Proposed for");
    expect(out).toContain("Invoices are monthly");
    expect(out).toContain("Billing TDD");
    expect(out).toContain("Tax TDD");
  });

  it("has the two buttons, off while busy", () => {
    expect(html()).toContain(">Approve<");
    expect(html()).toContain(">Use an existing domain<");
    expect(html(true).match(/disabled=""/g)).toHaveLength(2);
  });
});
