import { describe, expect, it } from "vitest";
import { canAccept, choiceReply } from "./items";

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

describe("choiceReply", () => {
  const choices = ["A: 3 days", "B: 7 days"];
  it("sends the one picked choice", () => {
    expect(choiceReply(choices, ["B: 7 days"], null)).toBe("B: 7 days");
  });
  it("sends the picked choices in the order of the item, then Other", () => {
    expect(choiceReply(choices, ["B: 7 days", "A: 3 days"], " 5 days ")).toBe(
      "A: 3 days\nB: 7 days\n5 days",
    );
  });
  it("sends nothing while nothing is picked and Other is empty", () => {
    expect(choiceReply(choices, [], "  ")).toBe("");
  });
});
