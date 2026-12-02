import { describe, expect, it } from "vitest";
import {
  CHOICE_START,
  callChoices,
  canAccept,
  choiceReducer,
  choiceReply,
} from "./items";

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

// Intent (owner, 2026-12-01): the last choice is "Other:" with a text box. The text box is
// enabled only while "Other:" is selected. With check boxes nothing is selected at the
// start, and "Select all" selects each choice.
describe("choiceReducer", () => {
  const choices = ["A", "B", "C"];
  const typed = { ...CHOICE_START, other: true, text: "my answer" };

  it("starts with nothing selected and Other off", () => {
    expect(CHOICE_START).toEqual({ picked: [], other: false, text: "" });
  });

  it("selects one radio choice and turns Other off, but keeps the typed text", () => {
    const next = choiceReducer(typed, {
      type: "pick",
      choice: "B",
      multiple: false,
    });
    expect(next).toEqual({ picked: ["B"], other: false, text: "my answer" });
    // the text of a deselected Other is not sent
    expect(
      choiceReply(choices, next.picked, next.other ? next.text : null),
    ).toBe("B");
  });

  it("selecting Other with radio buttons deselects the choice", () => {
    const picked = { picked: ["A"], other: false, text: "" };
    expect(
      choiceReducer(picked, { type: "other", on: true, multiple: false }),
    ).toEqual({
      picked: [],
      other: true,
      text: "",
    });
  });

  it("toggles a check box and keeps the others and Other", () => {
    let s = choiceReducer(typed, { type: "pick", choice: "A", multiple: true });
    s = choiceReducer(s, { type: "pick", choice: "C", multiple: true });
    expect(s).toEqual({ picked: ["A", "C"], other: true, text: "my answer" });
    s = choiceReducer(s, { type: "pick", choice: "A", multiple: true });
    expect(s.picked).toEqual(["C"]);
    s = choiceReducer(s, { type: "other", on: false, multiple: true });
    expect(s).toEqual({ picked: ["C"], other: false, text: "my answer" });
  });

  it("Select all selects each choice, and Clear deselects all and Other", () => {
    const all = choiceReducer(typed, { type: "all", choices });
    expect(all).toEqual({ picked: choices, other: true, text: "my answer" });
    expect(choiceReducer(all, { type: "clear" })).toEqual({
      picked: [],
      other: false,
      text: "my answer",
    });
  });

  it("a reply typed while the item has no choices yet selects Other", () => {
    // the choices come later than the item: the text must not be locked then
    const s = choiceReducer(CHOICE_START, {
      type: "text",
      text: "hello",
      free: true,
    });
    expect(s).toEqual({ picked: [], other: true, text: "hello" });
    expect(
      choiceReducer(CHOICE_START, { type: "text", text: "x", free: false })
        .other,
    ).toBe(false);
  });

  it("goes back to the start after the reply is sent", () => {
    expect(choiceReducer(typed, { type: "sent" })).toEqual(CHOICE_START);
  });
});

// Intent (owner, 2026-12-01): the list "The agent's calls" of a plan shows one check box for
// each call, so the owner keeps the calls that are selected. The page reads the calls from
// the text of the list, which code writes: "<n>. <work order>: <question> → Call: <call>".
describe("callChoices", () => {
  const text = [
    "The agent's calls",
    "",
    "The coding agent would decide these points itself. Accept keeps them all.",
    "",
    "1. WO-LIB3-01: Which page is first? → Call: The orders page.",
    "2. WO-LIB3-02: Which port does the web use? → Call: Port 8080.",
    "12. WO-LIB3-02: How long is a hold? → Call: 3 days: see 4. below → Call: none.",
  ].join("\n");

  it("gives one choice for each call, with its number and its work order", () => {
    expect(callChoices(text)).toEqual([
      {
        n: 1,
        label: "WO-LIB3-01: Which page is first? Call: The orders page.",
      },
      {
        n: 2,
        label: "WO-LIB3-02: Which port does the web use? Call: Port 8080.",
      },
      {
        n: 12,
        label:
          "WO-LIB3-02: How long is a hold? Call: 3 days: see 4. below → Call: none.",
      },
    ]);
  });

  it("gives none for a list that code did not write (a design round's list)", () => {
    expect(
      callChoices("The agent's calls\n\n1. Use one file for the port."),
    ).toEqual([]);
  });
});

// Reviewer finding: the reply of "Other:" was sent two times when the keep failed after it,
// and Send on a list of calls cleared the ticks. After a saved reply only the text goes.
describe("choiceReducer after a reply on a list of calls", () => {
  it("clears the text and Other, and keeps the selected calls", () => {
    const state = { picked: ["A", "C"], other: true, text: "a note" };
    expect(choiceReducer(state, { type: "replied" })).toEqual({
      picked: ["A", "C"],
      other: false,
      text: "",
    });
  });
});
