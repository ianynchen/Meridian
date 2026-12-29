import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { type DevView, StartConfirm } from "./Development";

const html = (needs: DevView["needs"]) =>
  renderToStaticMarkup(
    createElement(StartConfirm, {
      view: {
        needs,
        runs: [],
        start: { on: true, wave: 1, why: null },
      } as unknown as DevView,
      queue: { waves: [] } as never,
      busy: false,
      onStart: () => {},
      onCancel: () => {},
    }),
  );

describe("StartConfirm", () => {
  it("has one warning for each project that is not complete, with a link to it, above its buttons", () => {
    const page = html([
      { id: "a", title: "A", text: "is not complete: x." },
      { id: "b", title: "B", text: "was stopped at 4 of 7 work orders." },
    ]);
    expect(page).toContain(
      '<p class="warnline"><a href="/projects/a">A</a> is not complete: x.</p>',
    );
    const last =
      '<a href="/projects/b">B</a> was stopped at 4 of 7 work orders.</p>';
    expect(page).toContain(last);
    expect(page.indexOf(last)).toBeLessThan(page.indexOf("<button"));
    expect(page).toContain("Start wave 1</button>");
  });
  it("has no warning when nothing is needed", () => {
    expect(html([])).not.toContain("warnline");
  });
});
