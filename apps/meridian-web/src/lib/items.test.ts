import { describe, expect, it } from "vitest";
import { canAccept } from "./items";

const q = { kind: "question", reopened: false, replies: ["Why?"] };

describe("canAccept", () => {
  it("hides Accept on an unanswered question", () => {
    expect(canAccept(q)).toBe(false);
  });
  it("shows Accept on a question after a reply", () => {
    expect(canAccept({ ...q, replies: ["Why?", "Final."] })).toBe(true);
  });
  it("keeps the calls list, a reopened question and a recommendation", () => {
    expect(canAccept({ ...q, item_class: "agent-calls" })).toBe(true);
    expect(canAccept({ ...q, reopened: true })).toBe(true);
    expect(canAccept({ ...q, kind: "recommendation" })).toBe(true);
  });
  it("never shows Accept on a comment", () => {
    expect(canAccept({ ...q, kind: "comment", replies: ["a", "b"] })).toBe(
      false,
    );
  });
});
