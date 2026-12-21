import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Views } from "./Views";

describe("decisions Views", () => {
  it("links the two views, with the count of open proposals on Domains", () => {
    const html = renderToStaticMarkup(
      Views({ current: "domains", proposals: 2 }),
    );
    expect(html).toContain('<a href="/decisions">Waits on you</a>');
    expect(html).toContain(
      '<a aria-current="page" href="/decisions/domains">Domains <span class="count">2</span></a>',
    );
  });

  it("shows no count when no proposal is open or while it loads", () => {
    expect(
      renderToStaticMarkup(Views({ current: "waits", proposals: 0 })),
    ).not.toContain("count");
    expect(
      renderToStaticMarkup(Views({ current: "waits", proposals: null })),
    ).not.toContain("count");
  });
});
