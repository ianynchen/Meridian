import { describe, expect, it } from "vitest";
import { unwrapped, wordDiff } from "./wordDiff";

const kept = (text: string) => ({ kind: "kept", text });
const removed = (text: string) => ({ kind: "removed", text });
const added = (text: string) => ({ kind: "added", text });

describe("wordDiff", () => {
  it("shows a changed word, the old one first", () =>
    expect(
      wordDiff("Raise a finding only.", "Raise one finding only."),
    ).toEqual([
      kept("Raise "),
      removed("a "),
      added("one "),
      kept("finding only."),
    ]));
  it("keeps the longest common text", () =>
    expect(wordDiff("a b c d", "b x d")).toEqual([
      removed("a "),
      kept("b "),
      removed("c "),
      added("x "),
      kept("d"),
    ]));
  it("has only one kind for a new, a removed and an equal text", () => {
    expect(wordDiff("", "New text")).toEqual([added("New text")]);
    expect(wordDiff("Old text", "")).toEqual([removed("Old text")]);
    expect(wordDiff("Same text", "Same text")).toEqual([kept("Same text")]);
    expect(wordDiff("", "")).toEqual([]);
  });
  it("does not call a line that is only wrapped again a change", () =>
    expect(wordDiff("one two\nthree", "one\ntwo three")).toEqual([
      kept("one\ntwo three"),
    ]));
  it("gives the whole new text back from what is kept and added", () => {
    const after = "- **One:** a\n\n- two b\n";
    const parts = wordDiff("- **One:** x\n- three\n", after);
    expect(
      parts
        .filter((p) => p.kind !== "removed")
        .map((p) => p.text)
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
