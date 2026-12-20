import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Views } from "./Views";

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
