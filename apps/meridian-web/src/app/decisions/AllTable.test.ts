import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { Row } from "../../lib/decisionFilter";
import { AllTable } from "./AllTable";

const row = (applies: Row["applies"]): Row => ({
  decision_id: "d1",
  outcome: "Retry 3 times",
  domain: "web",
  recorded_at: "2026-12-19T10:00:00Z",
  applies,
});
const none = { domain: "", system: "", module: "" };
const html = (rows: Row[], filter = none) =>
  renderToStaticMarkup(AllTable({ rows, filter, onFilter: () => {} }));

describe("AllTable", () => {
  it("links the outcome and names where it applies", () => {
    const out = html([
      row([
        { id: "s", kind: "system", name: "api", confirmed: true },
        { id: "m", kind: "module", name: "worker", confirmed: true },
      ]),
    ]);
    expect(out).toContain('<a href="/decisions/d1">Retry 3 times</a>');
    expect(out).toContain("api, worker");
    expect(out).toContain("19 Dec");
    expect(out).toContain("<label");
    expect(out).toContain("All");
  });
  it("says not pinned", () => expect(html([row([])])).toContain("not pinned"));
  it("says when nothing is promoted", () =>
    expect(html([])).toContain("No decision is promoted yet."));
  it("says when a filter matches nothing", () =>
    expect(html([row([])], { ...none, domain: "nope" })).toContain(
      "No decision matches.",
    ));
});
