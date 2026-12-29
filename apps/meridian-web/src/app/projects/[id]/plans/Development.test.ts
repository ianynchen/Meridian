import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { type DevView, StartConfirm } from "./Development";

const html = (needs: string[]) =>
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
  it("has one warning for each project that is not complete, above its buttons", () => {
    const lines = ["A is not complete: x.", "B was stopped."];
    const page = html(lines);
    expect(page.match(/warnline/g)).toHaveLength(2);
    expect(page.indexOf(lines[1])).toBeLessThan(page.indexOf("<button"));
    expect(page).toContain("Start wave 1</button>");
  });
  it("has no warning when nothing is needed", () => {
    expect(html([])).not.toContain("warnline");
  });
});
