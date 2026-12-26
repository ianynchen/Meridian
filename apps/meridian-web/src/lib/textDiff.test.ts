import { describe, expect, it } from "vitest";
import { textDiff, unwrapped } from "./textDiff";

/** The difference in one line: [-removed-] and {+added+}. */
const shown = (before: string, after: string) =>
  textDiff(before, after)
    .map(({ value, added, removed }) =>
      removed ? `[-${value}-]` : added ? `{+${value}+}` : value,
    )
    .join("");

describe("textDiff", () => {
  it("shows a changed word, the old one first", () =>
    expect(shown("Raise a finding only.", "Raise one finding only.")).toBe(
      "Raise [-a-]{+one+} finding only.",
    ));
  it("has only one kind for a new, a removed and an equal text", () => {
    expect(shown("", "New text")).toBe("{+New text+}");
    expect(shown("Old text", "")).toBe("[-Old text-]");
    expect(shown("Same text", "Same text")).toBe("Same text");
    expect(shown("", "")).toBe("");
  });
  it("does not call a line that is only wrapped again a change", () =>
    expect(shown("one two\nthree", "one\ntwo three")).toBe("one two three"));
  it("gives the whole new text back from what is kept and added", () => {
    const after = "- **One:** a\n\n- two b\n";
    expect(
      textDiff("- **One:** x\n- three\n", after)
        .filter((part) => !part.removed)
        .map((part) => part.value)
        .join(""),
    ).toBe(after);
  });
});

describe("unwrapped", () => {
  it("joins the lines of one paragraph and of one list item", () =>
    expect(unwrapped("one\ntwo\n\n- three\n  four\n- five\n")).toBe(
      "one two\n\n- three four\n- five\n",
    ));
  it("keeps the start of a list, a numbered list and a heading", () =>
    expect(unwrapped("Rules:\n- a\n\n1. b\n2. c\n## d")).toBe(
      "Rules:\n- a\n\n1. b\n2. c\n## d",
    ));
});
