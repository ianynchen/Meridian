import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { WorkOrder } from "@/lib/workOrder";
import { Breaks } from "./Breaks";

type Break = NonNullable<WorkOrder["breaks"]>[number];

const one: Break = {
  scenario: "SYS-SHOP-01",
  path: "billing/invoice.py",
  old: "  cents = price * 100",
  new: "  cents = price",
  why: "Billing reads dollars as cents.",
  result: "found",
};
const html = (breaks: Break[] | null) =>
  renderToStaticMarkup(createElement(Breaks, { breaks }));

describe("Breaks", () => {
  it("shows the scenario, the place, the reason and the two texts", () => {
    const out = html([one]);
    for (const text of [
      "SYS-SHOP-01",
      "billing/invoice.py",
      "Billing reads dollars as cents.",
      "  cents = price * 100</pre>",
      "  cents = price</pre>",
    ])
      expect(out).toContain(text);
  });
  it("shows each result in words", () => {
    const shown = (result: Break["result"]) =>
      html([{ ...one, result }]).match(/<span class="(tag [a-z]+)">([^<]+)/);
    expect(shown("found")?.slice(1)).toEqual(["tag ok", "found"]);
    expect(shown("not_found")?.slice(1)).toEqual(["tag you", "not found"]);
    expect(shown("not_tried")?.slice(1)).toEqual(["tag none", "not tried"]);
    expect(shown(null)?.slice(1)).toEqual(["tag none", "no result yet"]);
  });
  it("shows nothing for a component run and before the report", () => {
    expect(html(null)).toBe("");
    expect(html([])).toBe("");
  });
});
