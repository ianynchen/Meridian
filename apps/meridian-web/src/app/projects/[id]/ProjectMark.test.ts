import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { ProjectProgress } from "@/lib/progress";
import { StateRow } from "./ProjectMark";

const project: ProjectProgress = {
  id: "p1",
  title: "Refund page",
  state: "in_progress",
  system: { id: null, name: null, source: "none", missing: null },
  stages: [],
  where: [],
  more: 0,
  waits: [],
  waiting: 0,
  ready: null,
  agent_working: false,
  paused: false,
  orders_done: 0,
  orders: 0,
  by_component: [],
  needs: [],
  needed_by: [],
  mark: null,
  error: null,
};
const html = (over: Partial<ProjectProgress>) =>
  renderToStaticMarkup(
    StateRow({
      project: { ...project, ...over },
      off: false,
      onAsk: () => {},
      onReopen: () => {},
    }),
  );
const buttons = (over: Partial<ProjectProgress>) =>
  [...html(over).matchAll(/<button[^>]*>([^<]*)/g)].map((m) => m[1]);

describe("StateRow", () => {
  it("offers both marks for a project that is not done", () => {
    const both = ["Mark as done", "Stop the project"];
    expect(buttons({})).toEqual(both);
    expect(buttons({ state: "not_started" })).toEqual(both);
  });
  it("offers only Open again for a marked project, and says who and when", () => {
    const mark = {
      kind: "stopped" as const,
      by: "human:o",
      at: "2026-12-12T12:00:00Z",
    };
    expect(buttons({ state: "stopped", mark })).toEqual(["Open again"]);
    expect(html({ state: "stopped", mark })).toContain(
      "Stopped by you on 12 December",
    );
  });
  it("offers nothing for a project whose work is done", () => {
    expect(buttons({ state: "done" })).toEqual([]);
  });
});
