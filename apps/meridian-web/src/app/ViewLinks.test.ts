import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ViewLinks } from "./ViewLinks";

const links = [
  { view: "a", name: "Alpha", href: "/a" },
  { view: "b", name: "Beta", href: "/b" },
];

describe("ViewLinks", () => {
  it("marks the current link and shows a count where there is one", () => {
    const html = renderToStaticMarkup(
      ViewLinks({ links, current: "b", counts: { b: 3 } }),
    );
    expect(html).toContain(
      '<a aria-current="page" href="/b">Beta <span class="count">3</span></a>',
    );
    expect(html).toContain('<a href="/a">Alpha</a>');
  });

  it("shows no count with no counts", () => {
    expect(
      renderToStaticMarkup(ViewLinks({ links, current: "a", counts: null })),
    ).not.toContain("count");
  });
});
