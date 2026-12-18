import { createElement, Fragment } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { claimShown } from "./ResearchClaim";

const html = (fields: Record<string, unknown>, field: string) =>
  renderToStaticMarkup(
    createElement(Fragment, null, claimShown(fields)[field][1]),
  );

describe("claimShown", () => {
  it("says the status in words, and keeps a status that it does not know", () => {
    expect(claimShown({ status: "cited" }).status).toEqual([
      "Status",
      "cited from the web",
    ]);
    expect(claimShown({ status: "new-one" }).status[1]).toBe("new-one");
  });

  it("links a web page, and keeps an address that is not http or https as text", () => {
    expect(html({ url: "https://example.org/a" }, "url")).toBe(
      '<a href="https://example.org/a" target="_blank" rel="noreferrer">https://example.org/a</a>',
    );
    expect(html({ url: "javascript:alert(1)" }, "url")).toBe(
      "javascript:alert(1)",
    );
    expect(
      html({ url: ["https://a.org", "https://b.org"] }, "url"),
    ).not.toContain("<a");
  });

  it("links each code cite; a decision cite and one string are text and one cite", () => {
    const cite = "github.com/o/r@4c1e9aa:src/a.py#L1-L2";
    expect(
      html({ evidence: [cite, cite, "binnacle:m:DEC-1"] }, "evidence"),
    ).toBe(
      `<div><a href="https://github.com/o/r/blob/4c1e9aa/src/a.py#L1-L2" target="_blank" rel="noreferrer">${cite}</a></div>`.repeat(
        2,
      ) + "<div>binnacle:m:DEC-1</div>",
    );
    expect(html({ evidence: "binnacle:m:DEC-1" }, "evidence")).toBe(
      "<div>binnacle:m:DEC-1</div>",
    );
  });

  it("gives the two sources different labels", () => {
    const shown = claimShown({});
    expect([shown.url[0], shown.evidence[0]]).toEqual([
      "Web page",
      "Code or decision",
    ]);
  });
});
