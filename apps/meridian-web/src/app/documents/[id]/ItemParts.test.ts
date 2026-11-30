import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { components } from "@/lib/generated/api";
import { type Api, WaitingFold } from "./ItemParts";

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
  },
  gates: true,
  reply_authors: ["agent:review"],
  created_at: "2026-11-30T00:00:00Z",
};

function fold(item: Item, answerWhy?: string): string {
  return renderToStaticMarkup(
    createElement(WaitingFold, {
      item,
      line: "The loan has no due date.",
      api: {} as Api,
      act: async () => {},
      busy: false,
      answerWhy,
    }),
  );
}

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
