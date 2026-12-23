import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { Row } from "../../lib/decisionFilter";
import { AllTable } from "./AllTable";

const row = (
  applies: Row["applies"],
  readers: Row["readers"] = ["design", "code"],
): Row => ({
  decision_id: "d1",
  outcome: "Retry 3 times",
  domain: "web",
  recorded_at: "2026-12-19T10:00:00Z",
  applies,
  readers,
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
  });
  it("labels each select, with All first", () => {
    const out = html([row([])]);
    for (const l of ["Domain", "System", "Module"])
      expect(out).toMatch(new RegExp(`<label>${l}<select[^>]*>`));
    expect(
      out.match(/<select[^>]*><option value=""( selected="")?>All<\/option>/g),
    ).toHaveLength(3);
  });
  it("shows no filters when there are no rows", () =>
    expect(html([])).not.toContain("<select"));
  it("calls onFilter with the new value and the other keys unchanged", () => {
    const calls: unknown[] = [];
    const filter = { domain: "web", system: "", module: "m" };
    const tree = AllTable({
      rows: [row([])],
      filter,
      onFilter: (f) => calls.push(f),
    });
    const selects: {
      props: { value: string; onChange: (e: unknown) => void };
    }[] = [];
    const walk = (n: unknown): void => {
      if (Array.isArray(n)) {
        n.forEach(walk);
        return;
      }
      if (!n || typeof n !== "object") return;
      const x = n as { type?: unknown; props?: { children?: unknown } };
      if (x.type === "select") selects.push(x as never);
      walk(x.props?.children);
    };
    walk(tree);
    expect(selects.length).toBe(3);
    selects[1].props.onChange({ target: { value: "api" } });
    expect(calls).toEqual([{ domain: "web", system: "api", module: "m" }]);
  });
  it("shows everything and the only reader, and offers no filter for it", () => {
    const out = html([
      row(
        [{ id: "e", kind: "everything", name: "everything", confirmed: true }],
        ["design"],
      ),
    ]);
    expect(out).toContain(">everything · design only</td>");
    expect(out).not.toContain('<option value="everything"');
  });
  it("says not pinned", () => expect(html([row([])])).toContain("not pinned"));
  it("says when nothing is in force", () =>
    expect(html([])).toContain("No decision is in force yet."));
  it("says when a filter matches nothing", () =>
    expect(html([row([])], { ...none, domain: "nope" })).toContain(
      "No decision matches.",
    ));
});
