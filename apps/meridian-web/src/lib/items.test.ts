import { describe, expect, it } from "vitest";
import { canAccept } from "./items";

const q = { kind: "question", reopened: false, owner_replied: false };

describe("canAccept", () => {
  it("hides Accept on an unanswered question", () => {
    expect(canAccept(q)).toBe(false);
  });
  it("shows Accept on a question after a reply", () => {
    expect(canAccept({ ...q, owner_replied: true })).toBe(true);
  });
  it("keeps the calls list, a reopened question and a recommendation", () => {
    expect(canAccept({ ...q, item_class: "agent-calls" })).toBe(true);
    expect(canAccept({ ...q, reopened: true })).toBe(true);
    expect(canAccept({ ...q, kind: "recommendation" })).toBe(true);
  });
  it("never shows Accept on a comment", () => {
    expect(canAccept({ ...q, kind: "comment", owner_replied: true })).toBe(
      false,
    );
  });
});
