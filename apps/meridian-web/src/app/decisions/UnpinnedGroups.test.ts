import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { UnpinnedGroups } from "./UnpinnedGroups";

describe("UnpinnedGroups", () => {
  it("says the transition is over for an empty list", () =>
    expect(
      renderToStaticMarkup(UnpinnedGroups({ groups: [], row: () => null })),
    ).toContain(
      "Each decision says what it applies to. The transition is over.",
    ));
  it("heads each group with its count", () => {
    const out = renderToStaticMarkup(
      UnpinnedGroups({
        groups: [
          { key: "k", heading: "No proposal", count: "3 decisions", rows: [] },
        ],
        row: () => null,
      }),
    );
    expect(out).toContain(
      '<h2>No proposal <span class="sys-meta">3 decisions</span></h2>',
    );
  });
});
