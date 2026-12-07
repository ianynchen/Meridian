import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Markdown } from "./Markdown";

const render = (text: string) =>
  renderToStaticMarkup(createElement(Markdown, { text }));

describe("Markdown", () => {
  it("shows raw HTML in the text as text, not as elements", () => {
    const html = render(
      'Before.\n\n<script>alert("x")</script>\n\nA line <img src="x" onerror="alert(1)"> here.\n',
    );
    expect(html).not.toMatch(/<script|<img/);
    expect(html).toContain("&lt;script&gt;alert(");
    expect(html).toContain("&lt;img src=");
  });

  it("draws GFM tables and gives the ## and ### headings their slugs", () => {
    const html = render(
      "## Endpoints\n\n| Method | Path |\n| --- | --- |\n| GET | `/orders` |\n\n### Endpoints\n",
    );
    expect(html).toContain('<h2 id="endpoints">Endpoints</h2>');
    expect(html).toContain('<h3 id="endpoints-2">Endpoints</h3>');
    expect(html).toContain("<table>");
  });

  it("keeps a mermaid block as code until it is drawn in the browser", () => {
    const html = render("```mermaid\nsequenceDiagram\n  A->>B: hi\n```\n");
    expect(html).toContain("sequenceDiagram");
    expect(html).toContain("<pre>");
  });

  it("leaves out the first # line when it is the first block; a later # is an h2", () => {
    const html = render("# orders-api\n\n## Overview\n\n# Appendix\n");
    expect(html).not.toContain("orders-api");
    expect(html).toContain('<h2 id="overview">Overview</h2>');
    expect(html).toContain("<h2>Appendix</h2>");
    expect(html).not.toContain("<h1");
  });

  it("keeps a # line that is not the first block", () => {
    expect(render("Intro.\n\n# Title\n")).toContain("<h2>Title</h2>");
  });
});
