import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { components } from "@/lib/generated/api";
import { type Api, ItemText, WaitingFold } from "./ItemParts";

type Item = components["schemas"]["ItemOut"];

const ITEM: Item = {
  id: "11111111-2222-3333-4444-555555555555",
  kind: "finding",
  item_class: "missing",
  severity: "blocking",
  block_id: "b1",
  section: "Contracts",
  text: "The loan has no due date. It needs one.",
  state: "open",
  reason: null,
  reopened: false,
  can_defer: false,
  replies: ["The loan has no due date. It needs one."],
  owner_replied: false,
  origin: null,
  explanation: {
    background: "A loan is a book that a member has.",
    plain: "The loan has no due date.",
    says: [],
    absent: null,
    effect: "A member keeps the book.",
    choices: [],
  },
  gates: true,
  reply_authors: ["agent:review"],
  created_at: "2026-11-30T00:00:00Z",
  example: null,
};

function fold(item: Item, answerWhy?: string, openAtStart = false): string {
  return renderToStaticMarkup(
    createElement(WaitingFold, {
      item,
      line: "The loan has no due date.",
      api: {} as Api,
      act: async () => {},
      busy: false,
      answerWhy,
      openAtStart,
      onAnswered: () => {},
    }),
  );
}

// Reviewer finding: a list of calls that is closed has no check boxes, so its text must
// show the calls; and a numbered line that is no call must never go.
describe("ItemText of a list of calls", () => {
  const text =
    "The agent's calls\n\nTick the calls that you keep.\n\n1. WO-LIB3-01: Which page? → Call: The orders page.\n2. A line that code did not write.";
  const list = { ...ITEM, kind: "question", item_class: "agent-calls", text };
  const shown = (item: Item) =>
    renderToStaticMarkup(createElement(ItemText, { item }));

  it("leaves out only the calls that the check boxes show, while the list is open", () => {
    const html = shown(list);
    expect(html).not.toContain("Which page?");
    expect(html).toContain("2. A line that code did not write.");
  });

  it("shows each call of a list that is closed", () => {
    expect(shown({ ...list, state: "accepted" })).toContain(
      "1. WO-LIB3-01: Which page? → Call: The orders page.",
    );
  });
});

describe("WaitingFold", () => {
  it("turns the suggest check box off, with the reason, when the agent cannot start", () => {
    const html = fold(ITEM, "Wait for the agent's run to finish.");
    expect(html).toMatch(
      /<input type="checkbox" disabled="" aria-describedby="why-[^"]+"\/>Suggest edit from this answer/,
    );
    expect(html).toContain(">Wait for the agent&#x27;s run to finish.</p>");
    expect(html).toContain(">Send</button>");
  });

  it("opens to the full note, the explanation and the reply and accept controls", () => {
    const html = fold(ITEM);
    expect(html).toMatch(
      /^<details><summary>blocking: The loan has no due date\.<\/summary>/,
    );
    expect(html).toContain("It needs one.");
    expect(html).toContain("A loan is a book that a member has.");
    expect(html).toContain(">Accept</button>");
    expect(html).toContain("Reply<textarea");
    expect(html).toMatch(
      /<input type="checkbox" checked=""\/>Suggest edit from this answer/,
    );
    expect(html).toContain(">Send</button>");
  });

  // Intent (owner, 2026-12-01): the last choice is "Other:" with a text box that is in
  // view and disabled until "Other:" is selected; with check boxes nothing is selected at
  // the start, and "Select all" is there.
  it("shows the choices as radio buttons, with Other and its disabled text box last", () => {
    const explanation = {
      ...(ITEM.explanation as NonNullable<Item["explanation"]>),
      choices: ["A: 3 days", "B: 7 days"],
    };
    const html = fold({ ...ITEM, explanation });
    expect(html).toContain("<legend>Choose one</legend>");
    expect(html.match(/type="radio"/g)).toHaveLength(3);
    expect(html).not.toMatch(/type="radio"[^>]*checked/);
    expect(html).toMatch(/A: 3 days<\/label>.*B: 7 days<\/label>.*Other:/);
    // the order of the two attributes in the tag does not matter
    const box = /<textarea[^>]*>/.exec(html)?.[0] ?? "";
    expect(box).toContain('aria-label="Other"');
    expect(box).toContain('disabled=""');
    expect(html).not.toContain(">Select all</button>");
  });

  it("shows check boxes with nothing selected, Select all and Clear, for the agent's calls", () => {
    const explanation = {
      ...(ITEM.explanation as NonNullable<Item["explanation"]>),
      choices: ["Keep call 1", "Keep call 2"],
    };
    const html = fold({
      ...ITEM,
      kind: "question",
      item_class: "agent-calls",
      explanation,
    });
    expect(html).toContain("<legend>Choose one or more</legend>");
    expect(html).not.toContain('type="radio"');
    const boxes = html.split("<fieldset")[1].split("</fieldset>")[0];
    expect(boxes.match(/type="checkbox"/g)).toHaveLength(3); // two choices and Other
    expect(boxes).not.toContain('checked=""');
    expect(boxes).toContain(">Select all</button>");
    expect(boxes).toContain(">Clear</button>");
    expect(boxes).toMatch(/<textarea[^>]*disabled=""/);
  });

  it("shows the calls of a plan's list as check boxes, with a button for the selected ones", () => {
    const html = fold({
      ...ITEM,
      kind: "question",
      item_class: "agent-calls",
      severity: "advisory",
      explanation: null,
      text: "The agent's calls\n\nTick the calls that you keep.\n\n1. WO-LIB3-01: Which page? → Call: The orders page.\n2. WO-LIB3-01: Which port? → Call: Port 8080.",
    });
    const boxes = html.split("<fieldset")[1].split("</fieldset>")[0];
    expect(boxes.match(/type="checkbox"/g)).toHaveLength(3); // two calls and Other
    expect(boxes).not.toContain('checked=""'); // none selected at the start
    expect(boxes).toContain("WO-LIB3-01: Which port? Call: Port 8080.");
    expect(boxes).toContain(">Select all</button>");
    // the selected calls are kept with one button, which waits for a selection
    expect(html).toMatch(
      /<button[^>]*disabled=""[^>]*>Keep the selected calls<\/button>/,
    );
    expect(html).not.toContain(">Accept</button>");
  });

  it("keeps the plain reply box, enabled, for an item with no choices", () => {
    const html = fold(ITEM);
    expect(html).not.toContain("<fieldset");
    expect(html).toContain("Reply<textarea");
    expect(html).not.toMatch(/<textarea[^>]*disabled/);
  });

  // Intent (owner, 2026-12-01): the owner did not see the reply section, because each line
  // was closed. A blocking question is open at the start. Its text shows the question, the
  // proposed call and the home apart, and the reply comes before the long explanation.
  // Measured on the real plan page: four open questions put the work orders 4,000 pixels
  // down. So the page opens only the first blocking question (`openAtStart`).
  it("is open at the start only when the page says so", () => {
    expect(fold(ITEM)).toMatch(/^<details>/);
    expect(fold(ITEM, undefined, true)).toMatch(/^<details open="">/);
  });

  it("shows the parts of a question of the executor pass apart, with no tag", () => {
    const html = fold({
      ...ITEM,
      kind: "question",
      item_class: null,
      text: "[plannable] Which level has the log line? A test reads it. Proposed call: Use info.\n\nHome: design",
    });
    expect(html).not.toContain("[plannable]");
    expect(html).toContain(
      "Which level has the log line? A test reads it.</p>",
    );
    expect(html).toContain("<dt>Proposed call</dt><dd>Use info.</dd>");
    expect(html).toContain(
      "<dt>The answer is kept in</dt><dd>the low-level TDD</dd>",
    );
  });

  it("puts the reply before the explanation, which is folded", () => {
    const html = fold(ITEM);
    expect(html.indexOf(">Send</button>")).toBeLessThan(
      html.indexOf("<summary>Explanation</summary>"),
    );
    expect(html).toContain("A loan is a book that a member has."); // still on the page
  });

  it("does not repeat the calls of a list above their check boxes", () => {
    const html = fold({
      ...ITEM,
      kind: "question",
      item_class: "agent-calls",
      severity: "advisory",
      explanation: null,
      text: "The agent's calls\n\nThe coding agent would decide these points itself.\n\n1. WO-LIB3-01: Which page? → Call: The orders page.",
    });
    expect(html.match(/Which page\?/g)).toHaveLength(1); // only in its check box
    expect(html).toContain(
      "The coding agent would decide these points itself.",
    );
  });

  it("has no item anchor, so the link still goes to the Items list", () => {
    const html = fold(ITEM);
    expect(html).not.toContain('id="item-');
    expect(html).toContain(`href="#item-${ITEM.id}"`);
  });

  it("shows no reply box on a reopened item", () => {
    const html = fold({ ...ITEM, reopened: true });
    expect(html).toContain(">Accept the point</button>");
    expect(html).not.toContain("Reply<input");
  });
});
