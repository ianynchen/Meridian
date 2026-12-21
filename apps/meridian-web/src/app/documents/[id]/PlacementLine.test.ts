import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { PlacementView } from "./PlacementLine";

const html = (
  state: "none" | "waiting" | "done",
  error: string | null,
  entries: number,
) =>
  renderToStaticMarkup(
    PlacementView({
      placement: { state, error, entries },
      busy: false,
      onTry: () => {},
    }),
  );

describe("PlacementView", () => {
  it("shows nothing for none, and for done with no entries", () => {
    expect(html("none", null, 0)).toBe("");
    expect(html("done", null, 0)).toBe("");
  });

  it("shows the Try now button only when the placement failed", () => {
    expect(html("waiting", null, 0)).not.toContain("<button");
    expect(html("waiting", "boom", 0)).toContain(">Try now</button>");
    expect(html("waiting", "boom", 0)).toContain(
      '<span role="status">Systems: Meridian could not add the planned entries (boom). It tries again.</span> <button',
    );
  });

  it("links to Systems when entries wait", () => {
    expect(html("done", null, 2)).toBe(
      '<p><span role="status">Systems: Meridian made 2 planned entries in Systems</span> <a href="/systems">Open Systems</a></p>',
    );
  });
});
