import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Views, viewCounts } from "./Views";

describe("Views", () => {
  it("marks the current view and shows each count", () => {
    const html = renderToStaticMarkup(
      Views({
        current: "modules",
        counts: { systems: 2, modules: 9, repos: 4 },
      }),
    );
    expect(html).toContain(
      '<a aria-current="page" href="/systems/modules">Modules <span class="count">9</span></a>',
    );
    expect(html).toContain(
      '<a href="/systems/repos">Repos <span class="count">4</span></a>',
    );
  });

  it("shows no count while the counts load", () => {
    expect(
      renderToStaticMarkup(Views({ current: "systems", counts: null })),
    ).not.toContain("count");
  });
});

describe("viewCounts", () => {
  it("counts the repos as the groups of the Modules view, a repo with no module too", () => {
    expect(
      viewCounts(3, [
        { repo: {}, modules: [1, 2] },
        { repo: {}, modules: [] },
        { repo: {}, modules: [3] },
      ]),
    ).toEqual({ systems: 3, modules: 3, repos: 3 });
  });

  it("leaves the group with no repo out of the repo count", () => {
    expect(
      viewCounts(1, [
        { repo: { id: "r" }, modules: [1] },
        { repo: null, modules: [2, 3] },
      ]),
    ).toEqual({ systems: 1, modules: 3, repos: 1 });
  });
});
