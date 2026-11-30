import { describe, expect, it } from "vitest";
import { ownerBriefNotes } from "./ownerBrief";

describe("ownerBriefNotes", () => {
  it("says nothing for a brief of the latest revision", () => {
    expect(ownerBriefNotes(3, 3, false)).toEqual([]);
  });

  it("says when the brief is from an older revision", () => {
    expect(ownerBriefNotes(2, 4, false)).toEqual([
      "This brief is from revision 2. The document is now at revision 4; the next review makes a new brief.",
    ]);
  });

  it("says a new brief is being written, also before the first one", () => {
    expect(ownerBriefNotes(null, 1, true)).toEqual([
      "A new brief is being written.",
    ]);
    expect(ownerBriefNotes(2, 3, true)).toHaveLength(2);
  });
});
