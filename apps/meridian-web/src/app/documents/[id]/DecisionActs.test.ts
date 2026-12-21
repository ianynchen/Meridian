import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { DecisionActs } from "./DecisionActs";

const base = {
  why: "",
  blocked: false,
  blockedWhy: undefined,
  onWhy: () => {},
  onPromote: () => {},
  onDecline: () => {},
};
const html = (domain_open: boolean) =>
  renderToStaticMarkup(
    DecisionActs({
      ...base,
      decision: {
        domain_open,
        proposed_domain: domain_open ? "billing" : null,
      },
    }),
  );

describe("DecisionActs", () => {
  it("shows the wait line and the link in place of the buttons when the domain is open", () => {
    const out = html(true);
    expect(out).toContain("Waits for the domain <code>billing</code>.");
    expect(out).toContain('<a href="/decisions/domains">Open Domains</a>');
    expect(out).not.toContain("Promote");
    expect(out).not.toContain("Decline");
  });

  it("shows Promote and Decline otherwise", () => {
    const out = html(false);
    expect(out).toContain(">Promote<");
    expect(out).toContain(">Decline<");
    expect(out).not.toContain("Open Domains");
  });
});
