import { describe, expect, it } from "vitest";
import type { ItemOut } from "./itemGroups";
import { openItemGroups } from "./itemGroups";

function item(over: Partial<ItemOut> = {}): ItemOut {
  return {
    id: "00000000-0000-0000-0000-000000000001",
    block_id: "b1",
    kind: "question",
    state: "open",
    section: "goals",
    severity: null,
    item_class: null,
    reason: null,
    reopened: false,
    replies: [],
    reply_authors: [],
    text: "Per week or per month?",
    can_defer: false,
    created_at: "2026-11-30T00:00:00Z",
    explanation: null,
    example: null,
    gates: false,
    origin: null,
    owner_replied: false,
    ...over,
  };
}

describe("openItemGroups", () => {
  it("keeps only open items and groups consecutive sections", () => {
    const groups = openItemGroups([
      item({ id: "1", section: "goals" }),
      item({ id: "2", section: "goals" }),
      item({ id: "3", section: "nfrs" }),
      item({ id: "4", section: "nfrs", state: "answered" }),
    ]);
    expect(groups.map(([s, xs]) => [s, xs.map((x) => x.id)])).toEqual([
      ["goals", ["1", "2"]],
      ["nfrs", ["3"]],
    ]);
  });

  it("labels an item without a section as removed text", () => {
    expect(openItemGroups([item({ section: null })])[0][0]).toBe(
      "Removed text",
    );
  });

  it("gives no groups for no open items", () => {
    expect(openItemGroups([item({ state: "accepted" })])).toEqual([]);
  });

  it("shows a closed item that a link names, in its place", () => {
    const groups = openItemGroups(
      [
        item({ id: "1", section: "goals" }),
        item({ id: "2", section: "nfrs", state: "answered" }),
        item({ id: "3", section: "nfrs", state: "accepted" }),
      ],
      ["2"],
    );
    expect(groups.map(([s, xs]) => [s, xs.map((x) => x.id)])).toEqual([
      ["goals", ["1"]],
      ["nfrs", ["2"]],
    ]);
  });

  // The API gives the closed items after all the open ones.
  it("puts a closed item in the group of its section, not in a second one", () => {
    const groups = openItemGroups(
      [
        item({ id: "1", section: "goals" }),
        item({ id: "2", section: "nfrs" }),
        item({ id: "3", section: "goals", state: "accepted" }),
        item({ id: "4", section: "goals", state: "rejected" }),
      ],
      ["3", "4"],
    );
    expect(groups.map(([s, xs]) => [s, xs.map((x) => x.id)])).toEqual([
      ["goals", ["1", "3", "4"]],
      ["nfrs", ["2"]],
    ]);
  });
});
