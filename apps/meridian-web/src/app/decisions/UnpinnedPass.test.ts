import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { UnpinnedPass } from "./UnpinnedPass";

const html = (pass: Record<string, unknown>, busy = false) =>
  renderToStaticMarkup(
    UnpinnedPass({
      pass: { state: "idle", left: 41, error: null, ...pass } as never,
      busy,
      onPropose: () => {},
    }),
  );

describe("UnpinnedPass", () => {
  it("offers the button while decisions are left and the pass is idle", () =>
    expect(html({})).toContain(">Propose for 41 decisions</button>"));
  it("says the agent reads while it runs, with no button", () => {
    const out = html({ state: "running" });
    expect(out).toContain("The agent reads the decisions…");
    expect(out).not.toContain("<button");
  });
  it("shows the error line", () =>
    expect(html({ error: "The agent failed." })).toContain(
      'role="alert">The agent failed.',
    ));
  it("shows nothing when none is left", () =>
    expect(html({ left: 0 })).toBe(""));
});
