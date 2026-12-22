import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { components } from "@/lib/generated/api";
import { UnpinnedRow } from "./UnpinnedRow";

type R = components["schemas"]["UnpinnedRowOut"];
const base: R = {
  decision_id: "d1",
  outcome: "Binnacle is the one store",
  scenario: "",
  domain: "web",
  source: "meridian:DEC-0016",
  hints: [],
  proposal: {
    applies: [{ id: "s1", kind: "system", name: "Portolan", confirmed: true }],
    domain: "architecture",
    proposed_domain: null,
    domain_open: false,
    reason: "It names the fleet.",
  },
};
const html = (r: R, over: Record<string, unknown> = {}) =>
  renderToStaticMarkup(
    UnpinnedRow({
      r,
      busy: false,
      error: "",
      onApprove: () => {},
      onOpen: () => {},
      onDiscard: () => {},
      ...over,
    }),
  );

describe("UnpinnedRow", () => {
  it("shows the decision, its source and the proposal; Approve, Change and Discard; no Skip", () => {
    const out = html(base);
    expect(out).toContain("Binnacle is the one store");
    expect(out).toContain('<span class="id">meridian:DEC-0016</span>');
    expect(out).toContain(
      "Proposed: domain architecture. &quot;It names the fleet.&quot;",
    );
    expect(out).toContain("Approve<");
    expect(out).toContain("Change<");
    expect(out).not.toContain("Choose");
    expect(out).not.toContain("Skip");
    expect(out).toContain("Discard<");
  });
  it("a row without a proposal, or with an empty one, has Choose only", () => {
    for (const proposal of [null, { ...base.proposal!, applies: [] }]) {
      const out = html({ ...base, proposal });
      expect(out).toContain("Choose<");
      expect(out).not.toContain("Approve");
      expect(out).not.toContain("Change<");
      expect(out).toContain("Discard<");
    }
  });
  it("an open domain: says so, links Domains, Approve is off with its reason", () => {
    const out = html({
      ...base,
      proposal: {
        ...base.proposal!,
        proposed_domain: "compliance",
        domain_open: true,
      },
    });
    expect(out).toContain("Waits for the domain <code>compliance</code>.");
    expect(out).toContain('<a href="/decisions/domains">Open Domains</a>');
    expect(out).toMatch(
      /<button(?=[^>]*aria-describedby="wait-d1")(?=[^>]*disabled="")[^>]*>Approve/,
    );
    expect(out).toContain('id="wait-d1"');
    expect(out).toContain("Change<");
  });
  it("shows a refusal at the row; buttons are off while busy", () => {
    expect(html(base, { error: "No." })).toContain('role="alert">No.');
    for (const proposal of [base.proposal, null]) {
      const out = html({ ...base, proposal }, { busy: true });
      const buttons = out.match(/<button[^>]*>/g) ?? [];
      expect(buttons.length).toBe(proposal ? 3 : 2);
      for (const b of buttons) expect(b).toContain('disabled=""');
    }
  });
});
