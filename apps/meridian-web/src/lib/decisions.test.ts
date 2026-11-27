import { describe, expect, it } from "vitest";
import { decisionsNote } from "./decisions";

const TEXT = "Ratify is not finished: the decisions are not recorded";

describe("decisionsNote", () => {
  it("shows nothing when the decisions are recorded", () => {
    expect(decisionsNote(null, false)).toBeNull();
  });
  it("offers a retry when the run can start", () => {
    expect(decisionsNote(TEXT, true)).toEqual({
      text: TEXT,
      retryLabel: "Retry recording the decisions",
    });
  });
  it("shows the notice with no retry while a run works", () => {
    expect(decisionsNote(TEXT, false)).toEqual({
      text: TEXT,
      retryLabel: null,
    });
  });
});
