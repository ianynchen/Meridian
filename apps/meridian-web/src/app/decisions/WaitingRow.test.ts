import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { components } from "@/lib/generated/api";
import { WaitingRow } from "./WaitingRow";

type W = components["schemas"]["WaitingOut"];
const w = (proposal: W["proposal"]): W => ({
  decision_id: "d1",
  item: "D-1",
  outcome: "Retry 3 times",
  scenario: "",
  document_id: "doc1",
  document: "Research",
  domain: "web",
  proposed_domain: null,
  domain_open: false,
  waits_for_design: false,
  proposal,
});
const html = (x: W, busy = false) =>
  renderToStaticMarkup(WaitingRow({ w: x, busy, onReview: () => {} }));

describe("WaitingRow", () => {
  it("shows the decision, its document as a link, the proposal and Review", () => {
    const out = html(
      w({
        applies: [
          { id: "s1", kind: "system", name: "api", confirmed: true },
          { id: "m1", kind: "module", name: "worker", confirmed: true },
        ],
        relation: "new",
        part: null,
        target: null,
      }),
    );
    expect(out).toContain("Retry 3 times");
    expect(out).toContain('<a href="/documents/doc1">Research</a>');
    expect(out).toContain("applies to api, worker · new");
    expect(out).toContain("Review");
    expect(out).not.toContain("Waits for a design");
  });

  it("waits for a design: says so, keeps the facts, offers no Review", () => {
    const out = html({ ...w(null), waits_for_design: true });
    expect(out).toContain("Waits for a design");
    expect(out).toContain(
      "It gets what it applies to when the design of its project is ratified.",
    );
    expect(out).toContain("Retry 3 times");
    expect(out).toContain('<a href="/documents/doc1">Research</a>');
    expect(out).not.toContain("<button");
    expect(out).not.toContain("no proposal");
  });

  it("shows both facts when the domain is open too", () => {
    const out = html({
      ...w(null),
      waits_for_design: true,
      domain_open: true,
      proposed_domain: "billing",
    });
    expect(out).toContain("Waits for a design");
    expect(out).toContain("Waits for the domain");
    expect(out).not.toContain("Review");
  });

  it("names the target of a relation", () => {
    const out = html(
      w({
        applies: [{ id: "s1", kind: "system", name: "api", confirmed: true }],
        relation: "replaces",
        part: null,
        target: {
          decision_id: "t1",
          outcome: "Old rule",
          scenario: "",
          domain: "web",
          applies: [],
          readers: ["design", "code"],
        },
      }),
    );
    expect(out).toContain("applies to api · replaces “Old rule”");
  });

  it("says nothing yet when the proposal has no entry", () => {
    expect(
      html(w({ applies: [], relation: "new", part: null, target: null })),
    ).toContain("applies to nothing yet · new");
  });

  it("says so when there is no proposal; Review is off while busy", () => {
    expect(html(w(null))).toContain("no proposal");
    expect(html(w(null), true)).toContain("disabled");
  });
});
