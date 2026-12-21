import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { DecisionActs } from "./DecisionActs";

const html = (domain_open: boolean) =>
  renderToStaticMarkup(
    DecisionActs({
      decision: {
        domain_open,
        proposed_domain: domain_open ? "billing" : null,
      },
    }),
  );

describe("DecisionActs", () => {
  it("shows the wait line and the Domains link, and no review link, when the domain is open", () => {
    const out = html(true);
    expect(out).toContain("Waits for the domain <code>billing</code>.");
    expect(out).toContain('<a href="/decisions/domains">Open Domains</a>');
    expect(out).not.toContain("Review in Decisions");
    expect(out).not.toContain("<button");
    expect(out).not.toContain("<input");
  });

  it("shows only the link to Decisions otherwise", () => {
    const out = html(false);
    expect(out).toContain('<a href="/decisions">Review in Decisions</a>');
    expect(out).not.toContain("<button");
    expect(out).not.toContain("<input");
    expect(out).not.toContain("Open Domains");
  });
});
