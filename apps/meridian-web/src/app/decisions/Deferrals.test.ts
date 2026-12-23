import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { components } from "@/lib/generated/api";
import { DeferralTable } from "./Deferrals";

type Row = components["schemas"]["DeferralOut"];
const row: Row = {
  id: "x1",
  module: { id: "m1", kind: "module", name: "Meridian CLI", confirmed: true },
  path: "store.py",
  line: 88,
  difference: "It does not retry.",
  reason: "The CLI calls the store one time.",
  tdd_id: "t1",
  work_order: "WO-WEB-03",
  title: "Show research",
  deferred_at: "2026-12-19T10:00:00Z",
};
const html = (rows: Row[], closing = "") =>
  renderToStaticMarkup(DeferralTable({ rows, closing, onClose: () => {} }));

describe("DeferralTable", () => {
  it("shows the module, the place, the reason and the day", () => {
    const out = html([row]);
    expect(out).toContain('<th scope="row">Meridian CLI</th>');
    expect(out).toContain("<code>store.py:88</code>");
    expect(out).toContain("The CLI calls the store one time.");
    expect(out).toContain("19 Dec");
  });
  it("links the work order whose review found it", () =>
    expect(html([row])).toContain(
      '<a href="/projects/t1/plans/work/WO-WEB-03?tdd=t1">Show research</a>',
    ));
  it("says when no module is known", () =>
    expect(html([{ ...row, module: null }])).toContain("not in a module"));
  it("names the place in each Close", () => {
    const out = html([row, { ...row, id: "x2", line: 90 }]);
    for (const line of [88, 90])
      expect(out).toMatch(
        new RegExp(
          `>Close<span class="sr-only"> the exception at store.py:${line}</span></button>`,
        ),
      );
  });
  it("takes no second press while one is closed, and keeps the focus", () => {
    expect(html([row], "x1")).toMatch(/<button[^>]*aria-disabled="true"/);
    expect(html([row])).not.toContain("aria-disabled");
  });
});
