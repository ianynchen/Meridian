import { describe, expect, it } from "vitest";
import { headings } from "./markdownToc";

describe("headings", () => {
  it("lists the ## and ### headings in order, with their depth", () => {
    const md = [
      "# orders-api",
      "## Overview",
      "Some text.",
      "### POST /orders",
      "#### Not listed",
      "## Endpoints ##",
    ].join("\n");
    expect(headings(md)).toEqual([
      { depth: 2, text: "Overview", slug: "overview" },
      { depth: 3, text: "POST /orders", slug: "post-orders" },
      { depth: 2, text: "Endpoints", slug: "endpoints" },
    ]);
  });

  it("gives each heading a unique slug", () => {
    const md = "## Calls\n### Calls\n## Calls\n";
    expect(headings(md).map((h) => h.slug)).toEqual([
      "calls",
      "calls-2",
      "calls-3",
    ]);
  });

  it("skips lines in fenced code and drops inline marks", () => {
    const md = [
      "```python",
      "## a comment, not a heading",
      "```",
      "## The `OrderService` and [catalog](https://x.test)",
      "### ¿?",
    ].join("\n");
    expect(headings(md)).toEqual([
      {
        depth: 2,
        text: "The OrderService and catalog",
        slug: "the-orderservice-and-catalog",
      },
      { depth: 3, text: "¿?", slug: "section" },
    ]);
  });

  it("keeps the heading text as it is drawn: only wrapping marks go", () => {
    const md = "## order_service and *the* **calls** of `a_b` and __x__\n";
    expect(headings(md)[0].text).toBe(
      "order_service and the calls of a_b and x",
    );
  });
});
