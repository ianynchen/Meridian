import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { Decisions as View } from "@/lib/decisionResults";
import type { WorkOrder } from "@/lib/workOrder";
import { Decisions } from "./Decisions";

const view: View = {
  checked: 14,
  results: (["obeyed", "not_obeyed", "deferred", "not_checked"] as const).map(
    (result, i) => ({
      decision_id: `d${i}`,
      outcome: `Decision ${i}`,
      applies: [
        { id: "m1", kind: "module", name: "Meridian CLI", confirmed: true },
      ],
      result,
    }),
  ),
  findings: [],
  others: 10,
  failed: null,
  acts: { on: true, why: null },
  check_again: { on: true, why: null },
};
const html = (decisions: View | null, locked = false) =>
  renderToStaticMarkup(
    createElement(Decisions, {
      v: { work_order: "WO-1", decisions } as WorkOrder,
      tddId: "t1",
      onView: () => {},
      reread: async () => {},
      locked,
      onBusy: () => {},
    }),
  );

describe("Decisions", () => {
  it("is absent when no check ran", () => expect(html(null)).toBe(""));
  it("says that no decision applies, with no table", () => {
    const out = html({ ...view, checked: 0, results: [], others: 0 });
    expect(out).toContain("No decision applies to this module.");
    expect(out).not.toContain("<table");
  });
  it("lists each decision that the change touches, with its result", () => {
    const out = html(view);
    for (const [i, text] of [
      "obeyed",
      "not obeyed",
      "deferred",
      "not checked",
    ].entries())
      expect(out).toMatch(
        new RegExp(
          `href="/decisions/d${i}">Decision ${i}</a>.*?>${text}</span>`,
        ),
      );
    expect(out).toContain("Meridian CLI");
    expect(out).toContain("the other 10 decisions");
  });
  it("offers Check again only after a check that failed", () => {
    expect(html(view)).not.toContain("Check again");
    const failed = "The decision check gave no answer: overloaded";
    const out = html({ ...view, failed });
    expect(out).toContain(`<p>${failed}</p>`);
    expect(out).toMatch(/<button type="button">Check again/);
  });
  it("turns Check again off with its own reason", () => {
    const why = "Meridian checks the decisions first.";
    const out = html({
      ...view,
      failed: "down",
      check_again: { on: false, why },
    });
    const id = out.match(new RegExp(`id="([^"]+)">${why}`))?.[1];
    expect(id).toBeTruthy();
    expect(out).toMatch(/<button[^>]*disabled=""[^>]*>Check again/);
    expect(out).toContain(`aria-describedby="${id}"`);
  });
  it("is off while the panel of the PR is open", () =>
    expect(html({ ...view, failed: "down" }, true)).toMatch(
      /<button[^>]*disabled=""[^>]*>Check again/,
    ));
});
