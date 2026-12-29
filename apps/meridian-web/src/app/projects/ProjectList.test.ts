import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { Filter, ProjectsAnswer } from "../../lib/progress";
import { ProjectList } from "./ProjectList";

const answer: ProjectsAnswer = {
  counts: {
    done: 0,
    in_progress: 0,
    not_started: 1,
    stopped: 0,
    waits: 0,
    ready: 0,
  },
  projects: [
    {
      id: "p1",
      title: "Customer survey",
      state: "not_started",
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
    },
  ],
};
const html = (filter: Filter | null = null) =>
  renderToStaticMarkup(ProjectList({ answer, filter, onFilter: () => {} }));

describe("ProjectList", () => {
  it("has the status line before a filter matches nothing, and says it there", () => {
    expect(html()).toMatch(/<p role="status"[^>]*><\/p>/);
    expect(html("waits")).toMatch(
      /<p role="status"[^>]*>No project waits on you now\./,
    );
    expect(html("waits")).not.toContain("Customer survey");
  });
});
