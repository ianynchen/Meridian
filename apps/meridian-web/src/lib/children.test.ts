import { describe, expect, it } from "vitest";
import type { BlockOut, ChildOut } from "./children";
import { childFor, startableItems } from "./children";

function block(label: string): BlockOut {
  return { block_id: `b-${label}`, fields: {}, label, markdown: null };
}

function child(item: string | null): ChildOut {
  return { id: `d-${item}`, title: "Api", state: "draft", item };
}

describe("startableItems", () => {
  it("gives the COMP labels with no child", () => {
    const blocks = [
      block("COMP-ACME-01"),
      block("COMP-ACME-02"),
      block("COMP-ACME-03"),
    ];
    const children = [child("COMP-ACME-02")];
    expect(startableItems(blocks, children)).toEqual(
      new Set(["COMP-ACME-01", "COMP-ACME-03"]),
    );
  });

  it("gives nothing when every item has its child", () => {
    expect(
      startableItems([block("COMP-ACME-01")], [child("COMP-ACME-01")]).size,
    ).toBe(0);
  });
});

describe("childFor", () => {
  it("finds a child by item", () => {
    const children = [child("COMP-ACME-01"), child("COMP-ACME-02")];
    expect(childFor("COMP-ACME-02", children)?.id).toBe("d-COMP-ACME-02");
  });

  it("is undefined when no child has the item", () => {
    expect(childFor("COMP-ACME-03", [child("COMP-ACME-01")])).toBeUndefined();
  });
});
