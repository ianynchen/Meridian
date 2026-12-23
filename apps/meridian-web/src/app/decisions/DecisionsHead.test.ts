import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import AllPage from "./all/page";
import DecisionsPage from "./page";

describe("the head of Decisions", () => {
  it.each([
    ["Waits on you", DecisionsPage],
    ["All", AllPage],
  ])("%s has New decision, also before there is a list", (_, Page) =>
    expect(renderToStaticMarkup(createElement(Page))).toMatch(
      /<div class="act"><a[^>]*href="\/decisions\/new"[^>]*>New decision<\/a>/,
    ),
  );
});
