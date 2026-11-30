import { describe, expect, it } from "vitest";
import type { BlockOut, PassageOut, SectionOut } from "./blockText";
import { blockParts, blockText } from "./blockText";

function section(over: Partial<SectionOut> = {}): SectionOut {
  return {
    id: "criteria",
    title: "Criteria",
    part: "structured",
    blocks: [],
    block_fields: [],
    item_fields: [],
    list_fields: [],
    shape_fields: [],
    choice: null,
    has_details: false,
    system_filled: false,
    record_fields: {},
    ...over,
  };
}

function block(over: Partial<BlockOut> = {}): BlockOut {
  return {
    block_id: "b1",
    label: "AC-ACME-001.1",
    fields: null,
    markdown: null,
    ...over,
  };
}

describe("blockText", () => {
  it("renders a narrative block without its mdid markers", () => {
    const markdown = "<!-- mdid:b1 -->\nA goal.";
    expect(blockText(block({ markdown }), section(), [])).toBe("A goal.");
  });

  it("renders a shape field as `name — sub: value; …`", () => {
    const b = block({
      fields: {
        criterion: { shape: "behavioural", given: "a card", when: "it fails" },
      },
    });
    expect(blockText(b, section({ shape_fields: ["criterion"] }), [])).toBe(
      "AC-ACME-001.1 — criterion: behavioural — given: a card; when: it fails",
    );
  });

  it("shows a list field comma-separated and cites a parent passage", () => {
    const passages: PassageOut[] = [
      {
        block_id: "REQ-1",
        section: "Requirements",
        text: "The operator retries.",
      },
    ];
    const b = block({ fields: { tags: ["a", "b"], requirement: "REQ-1" } });
    const sec = section({
      list_fields: ["tags"],
      block_fields: ["requirement"],
    });
    expect(blockText(b, sec, passages)).toBe(
      "AC-ACME-001.1 — tags: a, b; requirement: Requirements: The operator retries.",
    );
  });
});

describe("blockParts", () => {
  it("gives each field of an item block as a name and its text", () => {
    const b = block({
      fields: { statement: "It works.", tags: ["a", "b"], rows: [{ n: 1 }] },
    });
    const sec = section({
      list_fields: ["tags"],
      record_fields: { rows: [] },
    });
    expect(blockParts(b, sec, [])).toEqual([
      ["statement", "It works."],
      ["tags", "a, b"],
    ]);
  });

  it("gives a shape as one text and a cited passage by its section", () => {
    const passages: PassageOut[] = [
      { block_id: "REQ-1", section: "Requirements", text: "It retries." },
    ];
    const b = block({
      fields: {
        criterion: { shape: "behavioural", given: "a card", when: "it fails" },
        requirement: "REQ-1",
      },
    });
    const sec = section({
      shape_fields: ["criterion"],
      block_fields: ["requirement"],
    });
    expect(blockParts(b, sec, passages)).toEqual([
      ["criterion", "behavioural — given: a card; when: it fails"],
      ["requirement", "Requirements: It retries."],
    ]);
  });

  it("gives null for a narrative block", () => {
    expect(
      blockParts(block({ markdown: "A goal." }), section(), []),
    ).toBeNull();
  });
});
