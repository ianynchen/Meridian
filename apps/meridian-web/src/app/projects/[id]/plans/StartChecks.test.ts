import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { DevView } from "./Development";
import { StartChecks } from "./StartChecks";

type Start = DevView["starts"][number];

const red: Start = {
  repo_id: "r",
  repo: "shop",
  state: "red",
  text: "shop does not start on main (abc1234): exit 1",
  check_id: "c",
  output: "port 8080 is <in use>",
  ended_at: null,
  branch: "main",
};

const html = (
  starts: Start[],
  p: { paused?: boolean; asked?: string; off?: boolean } = {},
) =>
  renderToStaticMarkup(
    createElement(StartChecks, {
      view: {
        starts,
        paused: p.paused ?? false,
        start: { on: false, wave: 2, why: null },
      } as unknown as DevView,
      asked: p.asked ?? null,
      busy: false,
      off: p.off ?? false,
      onAgain: () => {},
      onAsk: () => {},
      onSkip: () => {},
      onCancel: () => {},
    }),
  );

describe("StartChecks", () => {
  it("has one status line that is always there, so a first line is announced once", () => {
    expect(html([])).toBe('<p role="status" class="sr-only"></p>');
    const page = html([
      red,
      { ...red, repo_id: "b", text: "api starts on main" },
    ]);
    expect(page).toContain(
      `<p role="status" class="sr-only">${red.text}. api starts on main</p>`,
    );
    expect(page.match(/role="status"/g)).toHaveLength(1);
  });

  it("has one full stop between two lines, also after a reason that ends with one", () => {
    const text = `${red.text}. Docker is off (Settings).`;
    const page = html([
      { ...red, text },
      { ...red, repo_id: "b", text: "api starts on main" },
    ]);
    expect(page).toContain(`${text} api starts on main</p>`);
  });

  it("has one line for each repo, and no button on one that is not red", () => {
    const page = html([
      { ...red, state: "passed", text: "shop starts on main (abc1234)" },
      {
        ...red,
        repo_id: "b",
        state: "due",
        text: "Meridian starts api on main",
      },
    ]);
    expect(page.match(/<li/g)).toHaveLength(2);
    expect(page).toContain("shop starts on main (abc1234)");
    expect(page).toContain("Meridian starts api on main");
    expect(page).not.toContain("<button");
    expect(page).not.toContain("<details");
    expect(page).not.toContain("waits on you");
  });

  it("a red one has its output, closed, and the two buttons with the repo's name", () => {
    const page = html([red]);
    expect(page).toContain(
      `${red.text} <span class="tag you">waits on you</span>`,
    );
    expect(page).toContain("<details");
    expect(page).not.toContain("<details open");
    expect(page).toContain("port 8080 is &lt;in use&gt;</pre>");
    expect(page).toMatch(/>Check again<span class="sr-only">: shop<\/span>/);
    expect(page).toMatch(
      />Continue without the check<span class="sr-only">: shop<\/span>/,
    );
    expect(html([{ ...red, output: "" }])).not.toContain("<details");
  });

  it("while development is paused, only Check again is off, with its reason", () => {
    const page = html([red], { paused: true });
    expect(page.match(/disabled=""/g)).toHaveLength(1);
    const id = page.match(/aria-describedby="([^"]+)"/)?.[1];
    expect(page).toContain(`id="${id}"`);
    expect(page).toContain("To check again, resume development first.");
  });

  it("asks before it goes on, in the place of the buttons", () => {
    const page = html([red], { asked: "c", off: true });
    expect(page).toContain("Continue without the check of shop?");
    expect(page).toContain(
      "The next wave starts on a main that does not start.",
    );
    expect(page).not.toContain("Check again");
    expect(page).toContain(">Cancel</button>");
    expect(page).not.toContain('disabled=""');
  });
});
