import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type { Place, ProjectProgress } from "@/lib/progress";
import { Next } from "./ProjectHead";

let path = "/projects/p1";
vi.mock("next/navigation", () => ({ usePathname: () => path }));

const place = (to: Partial<Place>): Place => ({
  text: "x",
  document_id: null,
  tdd_id: null,
  work_order: null,
  count: 0,
  kind: null,
  tag: null,
  repo: null,
  ...to,
});
const html = (over: Partial<ProjectProgress>, at = "/projects/p1") => {
  path = at;
  const project = { id: "p1", waits: [], ready: null, error: null, ...over };
  return renderToStaticMarkup(
    createElement(Next, { project: project as unknown as ProjectProgress }),
  );
};

describe("Next", () => {
  it("opens the first place that waits", () => {
    const waits = [
      place({ text: "Refunds (TDD)", document_id: "d", count: 2 }),
    ];
    const out = html({ waits });
    expect(out).toContain('href="/documents/d"');
    expect(out).toContain("2 items wait on you. Open the first: Refunds (TDD)");
  });
  it("gives the next step as a link, but as text on the page of that step", () => {
    const ready = place({ text: "Start wave 1", tdd_id: "t", kind: "step" });
    expect(html({ ready })).toContain('href="/projects/p1/plans"');
    const there = html({ ready }, "/projects/p1/plans");
    expect(there).toContain("Nothing waits on you. ");
    expect(there).toContain("Next: start wave 1");
    expect(there).not.toContain("href");
  });
  it("says that nothing waits for a marked project", () => {
    expect(html({})).toBe("<span>Nothing waits on you</span>");
  });
});
