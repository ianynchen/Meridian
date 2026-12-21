import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Views } from "./Views";

describe("decisions Views", () => {
  it("links the two views, with the count of open proposals on Domains", () => {
    const html = renderToStaticMarkup(
      Views({ current: "domains", proposals: 2, waits: 7, all: 4 }),
    );
    expect(html).toContain(
      '<a href="/decisions">Waits on you <span class="count">7</span></a>',
    );
    expect(html).toContain(
      '<a aria-current="page" href="/decisions/domains">Domains <span class="count">2</span></a>',
    );
  });

  it("links All, between Waits on you and Domains, with its count", () => {
    const html = renderToStaticMarkup(
      Views({ current: "all", proposals: 0, waits: 0, all: 4 }),
    );
    expect(html).toContain(
      '<a aria-current="page" href="/decisions/all">All <span class="count">4</span></a>',
    );
    expect(html.indexOf("Waits on you")).toBeLessThan(html.indexOf(">All"));
    expect(html.indexOf(">All")).toBeLessThan(html.indexOf("Domains"));
  });

  it("shows no count when no proposal is open or while it loads", () => {
    expect(
      renderToStaticMarkup(
        Views({ current: "waits", proposals: 0, waits: 0, all: 0 }),
      ),
    ).not.toContain("count");
    expect(
      renderToStaticMarkup(
        Views({ current: "waits", proposals: null, waits: null, all: null }),
      ),
    ).not.toContain("count");
  });
});

describe("decisions Views with no current view", () => {
  it("marks no link as current", () => {
    const html = renderToStaticMarkup(
      Views({ current: null, proposals: 0, waits: 1, all: 2 }),
    );
    expect(html).not.toContain("aria-current");
    expect(html).toContain('href="/decisions/all"');
  });
});
