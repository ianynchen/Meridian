import { createElement, isValidElement, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { components } from "@/lib/generated/api";
import { CHOICE_START, type ChoiceState } from "../../../lib/items";
import { ExampleForm, ExampleItem } from "./ExampleItem";
import { type Act, type Api, WaitingFold } from "./ItemParts";

type Item = components["schemas"]["ItemOut"];

const EXAMPLE = {
  requirement: "REQ-LIB-007",
  quote: "The system charges a fee for each calendar day that a book is late.",
  given: "a book that is due on Monday",
  when: "the reader returns it on Tuesday at 00:01",
  // biome-ignore lint/suspicious/noThenProperty: a part of the example, as the API names it
  then: "the fee is one full day",
  why: "one minute costs the same as a full day.",
  proposal: "Add a grace period of one hour.",
  current: true,
};
const ITEM: Item = {
  id: "11111111-2222-3333-4444-555555555555",
  kind: "question",
  item_class: "example",
  severity: "blocking",
  block_id: "b1",
  section: "Functional requirements",
  text: "the note",
  state: "open",
  reason: null,
  reopened: false,
  can_defer: false,
  replies: ["the note"],
  owner_replied: false,
  origin: null,
  explanation: null,
  gates: true,
  reply_authors: ["agent:review"],
  created_at: "2026-12-31T00:00:00Z",
  example: EXAMPLE,
};
const OLD: Item = { ...ITEM, example: { ...EXAMPLE, current: false } };
const CLOSED: Item = {
  ...ITEM,
  state: "accepted",
  reason: "Confirmed: added as AC-LIB-007.3",
};
const OUT_OF_DATE = "The text changed after this example. Press Review.";
const PROPOSAL: ChoiceState = {
  ...CHOICE_START,
  picked: [EXAMPLE.proposal],
};
const other = (text: string): ChoiceState => ({
  picked: [],
  other: true,
  text,
});

/** The buttons of the form for `item`, and the API calls that a press sends. `fails`: the
 * calls that the server refuses. */
function form(
  item: Item,
  {
    state = CHOICE_START,
    reason = "",
    busy = false,
    answerWhy = undefined as string | undefined,
    fails = [] as string[],
  } = {},
) {
  const calls: [string, unknown][] = [];
  const steps: unknown[] = [];
  let done: Promise<void> = Promise.resolve();
  const api = {
    POST: async (
      path: string,
      init: { params: { path: { item_id: string } }; body?: unknown },
    ) => {
      expect(init.params.path.item_id).toBe(ITEM.id);
      const name = path.replace("/items/{item_id}/", "");
      calls.push([name, init.body]);
      return fails.includes(name) ? { error: { detail: "no" } } : {};
    },
  } as unknown as Api;
  const act: Act = (call, after) => {
    done = call().then((r) => {
      if (!r.error) after?.();
    });
    return done;
  };
  const tree = ExampleForm({
    item,
    example: item.example ?? EXAMPLE,
    api,
    act,
    busy,
    answerWhy,
    state,
    choose: (a) => steps.push(a),
    reason,
    setReason: (r) => steps.push(r),
    onAnswered: (id) => steps.push(`answered ${id}`),
    ids: "x",
  });
  const buttons = new Map<string, { disabled?: boolean; title?: string }>();
  const walk = (node: ReactNode): void => {
    if (Array.isArray(node)) {
      for (const child of node) walk(child);
      return;
    }
    if (!isValidElement(node)) return;
    const p = node.props as { children?: ReactNode };
    if (node.type === "button") buttons.set(String(p.children), p as never);
    // a part component (ChoiceFields): read its output
    if (typeof node.type === "function")
      walk((node.type as (props: unknown) => ReactNode)(p));
    else walk(p.children);
  };
  walk(tree);
  return {
    buttons,
    calls,
    steps,
    press: async (name: string) => {
      const b = buttons.get(name) as { disabled?: boolean; onClick(): void };
      expect(b.disabled).toBe(false);
      b.onClick();
      await done;
    },
  };
}

describe("the three answers to an example", () => {
  it("has exactly three buttons", () => {
    expect([...form(ITEM).buttons.keys()]).toEqual([
      "Correct",
      "Change it",
      "Not useful",
    ]);
  });

  it("Correct sends accept only", async () => {
    const f = form(ITEM);
    await f.press("Correct");
    expect(f.calls).toEqual([["accept", undefined]]);
    expect(f.steps).toEqual([`answered ${ITEM.id}`]);

    const refused = form(ITEM, { fails: ["accept"] });
    await refused.press("Correct");
    expect(refused.steps).toEqual([]);
  });

  it("Change it sends the proposal as the reply, then asks for the edit", async () => {
    const f = form(ITEM, { state: PROPOSAL });
    await f.press("Change it");
    expect(f.calls).toEqual([
      ["reply", { body: EXAMPLE.proposal }],
      ["suggest", undefined],
    ]);
    expect(f.steps).toEqual([{ type: "sent" }]);
  });

  it("Change it sends the owner's own rule", async () => {
    const f = form(ITEM, { state: other(" Count full hours. ") });
    await f.press("Change it");
    expect(f.calls).toEqual([
      ["reply", { body: "Count full hours." }],
      ["suggest", undefined],
    ]);
  });

  it("does not ask for the edit when the reply is not saved, and keeps the choice", async () => {
    const f = form(ITEM, { state: PROPOSAL, fails: ["reply"] });
    await f.press("Change it");
    expect(f.calls.map(([name]) => name)).toEqual(["reply"]);
    expect(f.steps).toEqual([]);
  });

  it("does not send a saved reply again after a suggest that failed", async () => {
    const first = form(ITEM, { state: PROPOSAL, fails: ["suggest"] });
    await first.press("Change it");
    expect(first.steps).toEqual([]); // the choice stays, so the button stays on

    // the page read the document again: the reply is there
    const saved = { ...ITEM, replies: ["the note", EXAMPLE.proposal] };
    const second = form(saved, { state: PROPOSAL });
    await second.press("Change it");
    expect(second.calls).toEqual([["suggest", undefined]]);

    // another answer is a new reply
    const third = form(saved, { state: other("Two hours.") });
    await third.press("Change it");
    expect(third.calls.map(([name]) => name)).toEqual(["reply", "suggest"]);
  });

  it("Not useful sends reject with the reason, then empties the box", async () => {
    const f = form(ITEM, { reason: "Nobody does this." });
    await f.press("Not useful");
    expect(f.calls).toEqual([
      ["reject", { reason: "Nobody does this.", fix_in_child: false }],
    ]);
    expect(f.steps).toEqual(["", `answered ${ITEM.id}`]);
  });
});

describe("a button that is off says why", () => {
  const off = (f: ReturnType<typeof form>) =>
    Object.fromEntries(
      [...f.buttons].map(([name, b]) => [name, b.disabled ? b.title : "on"]),
    );

  it("without a choice or a reason", () => {
    expect(off(form(ITEM))).toEqual({
      Correct: "on",
      "Change it": "Choose an answer first.",
      "Not useful": "Write a reason first.",
    });
    expect(off(form(ITEM, { state: other("  "), reason: "  " }))).toEqual({
      Correct: "on",
      "Change it": "Write the other rule first.",
      "Not useful": "Write a reason first.",
    });
  });

  it("out of date: only Not useful is on", () => {
    expect(off(form(OLD, { state: PROPOSAL, reason: "Silly." }))).toEqual({
      Correct: OUT_OF_DATE,
      "Change it": OUT_OF_DATE,
      "Not useful": "on",
    });
  });

  it("while a run works: all three", () => {
    const answerWhy = "Wait for the agent's run to finish.";
    expect(
      off(
        form(ITEM, {
          state: PROPOSAL,
          reason: "Silly.",
          busy: true,
          answerWhy,
        }),
      ),
    ).toEqual({
      Correct: answerWhy,
      "Change it": answerWhy,
      "Not useful": answerWhy,
    });
  });

  it("out of date while a run works: Review is off too, so the line is to wait", () => {
    const answerWhy = "Wait for the agent's run to finish.";
    expect(off(form(OLD, { busy: true, answerWhy }))).toEqual({
      Correct: answerWhy,
      "Change it": answerWhy,
      "Not useful": answerWhy,
    });
  });

  it("while a block is open for an edit: the two that change the text", () => {
    const answerWhy = "Save or cancel the open edit first.";
    expect(
      off(form(ITEM, { state: PROPOSAL, reason: "Silly.", answerWhy })),
    ).toEqual({
      Correct: answerWhy,
      "Change it": answerWhy,
      "Not useful": "on",
    });
  });
});

describe("ExampleItem", () => {
  const actions = {
    api: {} as Api,
    act: async () => {},
    busy: false,
    onAnswered: () => {},
  };
  const html = (item: Item) =>
    renderToStaticMarkup(createElement(ExampleItem, { item, ...actions }));

  it("shows the quote, the three parts and why", () => {
    const shown = html(ITEM);
    for (const part of ["requirement", "quote", "given", "when", "then", "why"])
      expect(shown).toContain(EXAMPLE[part as "given"]);
    expect(shown).toContain("Is this what you want?");
    expect(shown.match(/type="radio"/g)).toHaveLength(2); // the proposal and Other
    expect(shown).not.toContain(OUT_OF_DATE);
    expect(shown).toContain("Reason why it is not useful<input");
  });

  it("has no reply box, no check box for the agent and no Defer", () => {
    const shown = html(ITEM);
    expect(shown).not.toContain("Suggest edit from this answer");
    expect(shown).not.toContain("Defer");
    expect(shown).not.toContain(">Send<");
    expect(shown).not.toContain("Reply<textarea");
  });

  it("out of date: the parts stay, and the line says what to do", () => {
    const shown = html(OLD);
    expect(shown).toContain(EXAMPLE.given);
    expect(shown).toContain(`>${OUT_OF_DATE}</p>`);
  });

  it("closed: its state, its reason and its parts, and nothing to press", () => {
    const shown = html(CLOSED);
    expect(shown).toContain("accepted — Confirmed: added as AC-LIB-007.3");
    expect(shown).toContain(EXAMPLE.then);
    expect(shown).not.toContain("<button");
    expect(shown).not.toContain(OUT_OF_DATE);
  });

  it("is the block of its line in Waiting on you, in place of the reply box", () => {
    const shown = renderToStaticMarkup(
      createElement(WaitingFold, { item: ITEM, line: "the line", ...actions }),
    );
    expect(shown).toContain(">Correct</button>");
    expect(shown).toContain(`href="#item-${ITEM.id}"`);
    expect(shown).not.toContain("the note");
    expect(shown).not.toContain(">Send<");
  });
});
