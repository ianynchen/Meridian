import { describe, expect, it } from "vitest";
import type { BlockOut, PassageOut, SectionOut } from "./blockText";
import {
  blockName,
  blockParts,
  blockText,
  idTargets,
  shownParts,
} from "./blockText";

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

// Intent (owner, 2026-12-01, the plan page): a work order must read as the design orders
// it: its title is its heading, its fields come in the declared order, and a field with no
// value is not shown.
describe("an item as the page shows it", () => {
  const sec = section({
    id: "work-orders",
    item_fields: ["title", "goal", "builds", "follows", "keeps", "no_proof"],
    list_fields: ["builds", "follows", "keeps"],
  });
  // the stored order of the keys is not the declared order
  const b = block({
    label: "WO-LIB3-01",
    fields: {
      goal: "A reader can renew a loan.",
      keeps: ["PC-LIB3-01"],
      title: "Renew a loan",
      builds: ["LF-LIB3-01", "CD-LIB3-01"],
      follows: [],
      no_proof: null,
    },
  });

  it("gives the title as the name of the item", () => {
    expect(blockName(b)).toBe("Renew a loan");
    expect(blockName(block({ fields: { name: "serve" } }))).toBe("serve");
    expect(blockName(block({ fields: { goal: "G." } }))).toBe("");
    expect(blockName(block({ markdown: "Text." }))).toBe("");
  });

  it("shows the fields in the declared order, without the name and the empty ones", () => {
    expect(shownParts(b, sec, [])).toEqual([
      ["goal", "A reader can renew a loan."],
      ["builds", "LF-LIB3-01, CD-LIB3-01"],
      ["keeps", "PC-LIB3-01"],
    ]);
  });

  it("keeps a field that the declaration does not name, after the declared ones", () => {
    const extra = block({ fields: { note: "N.", goal: "G." } });
    expect(shownParts(extra, sec, [])).toEqual([
      ["goal", "G."],
      ["note", "N."],
    ]);
  });
});

// Intent (owner, 2026-12-01): an id in a work order is a link to the item that it names:
// an item of this document, or an item of the parent document.
describe("idTargets", () => {
  it("finds the block of each id of the document and of its parent", () => {
    const sections = [
      section({
        id: "clarifications",
        blocks: [block({ block_id: "b-pc", label: "PC-LIB3-01", fields: {} })],
      }),
    ];
    const passages: PassageOut[] = [
      {
        block_id: "b-lf",
        section: "Flows",
        text: "LF-LIB3-01 — name: Renew a loan",
      },
      { block_id: "b-n", section: "Risks", text: "A narrative passage." },
    ];
    const targets = idTargets(sections, passages);
    expect(targets.get("PC-LIB3-01")).toEqual({
      blockId: "b-pc",
      section: "clarifications",
    });
    expect(targets.get("LF-LIB3-01")).toEqual({
      blockId: "b-lf",
      section: null,
    });
    expect(targets.size).toBe(2);
  });

  it("links an id that only a document above holds to that document", () => {
    const passages: PassageOut[] = [
      { block_id: "b-lf", section: "Flows", text: "LF-1 — name: Renew" },
    ];
    const places = {
      "AC-1": { document_id: "frd", block_id: "b-ac" },
      "LF-1": { document_id: "tdd", block_id: "b-lf" },
    };
    const targets = idTargets([], passages, places);
    expect(targets.get("AC-1")).toEqual({
      blockId: "b-ac",
      section: null,
      documentId: "frd",
    });
    expect(targets.get("LF-1")).toEqual({ blockId: "b-lf", section: null });
  });
});
