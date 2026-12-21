import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { components } from "@/lib/generated/api";
import { SystemItem } from "./SystemItem";

type Overview = components["schemas"]["SystemOverviewOut"];

const planned: Overview = {
  system: {
    id: "s1",
    name: "Shop",
    issues_url: null,
    created_at: new Date(2026, 11, 19, 10).toISOString(),
    state: "planned",
    planned_by: { id: "d1", title: "Shop checkout" },
  },
  members: [],
  tags: [
    { kind: "none", text: "planned", why: null },
    { kind: "you", text: "confirm the planned system", why: null },
  ],
  planned_modules: ["Checkout", "Catalog"],
};

const html = (s: Overview, onConfirm = () => {}) =>
  renderToStaticMarkup(SystemItem({ s, busy: false, onConfirm }));

describe("SystemItem", () => {
  it("shows a planned system with its tags, its TDD, its day and its planned modules", () => {
    const out = html(planned);
    expect(out).toContain('<span class="tag none">planned</span>');
    expect(out).toContain(
      '<span class="tag you">confirm the planned system</span>',
    );
    expect(out).toContain(
      'From the TDD <a href="/documents/d1">Shop checkout</a>, ratified 19 Dec. 2 planned modules: Checkout, Catalog.',
    );
    expect(out).toContain(
      '<button type="button" class="small">Confirm<span class="sr-only"> Shop</span></button>',
    );
  });

  it("shows a confirmed system as before, with no Confirm button", () => {
    const out = html({
      ...planned,
      system: { ...planned.system, state: "confirmed", planned_by: null },
      tags: [],
      planned_modules: [],
    });
    expect(out).not.toContain("<button");
    expect(out).toContain("No modules yet");
  });
});
