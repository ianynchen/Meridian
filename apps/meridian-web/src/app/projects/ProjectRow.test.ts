import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { ProjectProgress } from "../../lib/progress";
import { ProjectRow } from "./ProjectRow";

const project: ProjectProgress = {
  id: "p1",
  title: "Late-order alerts",
  state: "in_progress",
  system: { id: "s1", name: "Order Tracker", source: "chosen", missing: null },
  stages: [{ label: "Brief", state: "ok", text: "done" }],
  where: [
    {
      text: "Work orders: 4 of 7 done",
      document_id: null,
      tdd_id: "t",
      work_order: null,
      count: 0,
      kind: "count",
      tag: null,
      repo: null,
    },
    {
      text: "WO-PAY-05 review, repo order-api",
      document_id: null,
      tdd_id: "t",
      work_order: "WO-PAY-05",
      count: 0,
      kind: null,
      tag: "review",
      repo: "order-api",
    },
  ],
  more: 2,
  waits: [],
  waiting: 0,
  ready: null,
  agent_working: true,
  paused: false,
  orders_done: 4,
  orders: 7,
  by_component: [],
  needs: [
    {
      id: "p2",
      title: "Payment API",
      state: "in_progress",
      not_complete: "4 of 6 work orders are done",
    },
    { id: "p3", title: "Login", state: "done", not_complete: null },
  ],
  needed_by: [{ id: "p4", title: "Order history" }],
  mark: null,
  error: null,
};
const html = (over: Partial<ProjectProgress> = {}) =>
  renderToStaticMarkup(ProjectRow({ project: { ...project, ...over } }));
const text = (over?: Partial<ProjectProgress>) =>
  html(over).replace(/<[^>]*>/g, "");

describe("ProjectRow", () => {
  it("shows where a project in progress is, its dependencies and its stages", () => {
    const out = text();
    expect(out).toContain(
      "4 of 7 work orders done. Now: WO-PAY-05 in review, repo order-api; and 2 more",
    );
    expect(out).toContain(
      "Depends on Payment API: 4 of 6 work orders are done; Login: done",
    );
    expect(out).toContain("Needed by Order history");
    expect(out).toContain("agent working");
    expect(html()).toContain('class="strip"');
  });
  it("has no strip and no dependency for one that is done or stopped", () => {
    for (const state of ["done", "stopped"] as const) {
      expect(html({ state })).not.toContain('class="strip"');
      expect(text({ state })).not.toContain("Depends on");
    }
    expect(html({ state: "not_started" })).not.toContain('class="strip"');
  });
  it("says that the progress was not read, with no stage and no place", () => {
    const over = { error: "progress not read", where: [], stages: [], more: 0 };
    expect(text(over)).toContain("Progress not read.");
    expect(html(over)).not.toContain('class="strip"');
    expect(text({ ...over, state: "stopped", orders: 0 })).toContain(
      "Progress not read.",
    );
  });
});
