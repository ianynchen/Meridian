import { describe, expect, it } from "vitest";
import {
  cited,
  exportFileName,
  fieldLabel,
  readable,
  recordsTable,
  typeName,
} from "./readable";

describe("readable", () => {
  it("drops the block-id markers and keeps the text", () => {
    const md = "<!-- mdid:h1 -->\n# Title\n\n<!-- mdid:b2 -->\nSome text.\n";
    expect(readable(md)).toBe("# Title\n\nSome text.\n");
  });
  it("names the export file by the type and the title", () => {
    expect(exportFileName("Converter adapter", "low-level-tdd")).toBe(
      "low-level-tdd-converter-adapter.md",
    );
    expect(exportFileName("  ¿?  ", "prd")).toBe("prd.md");
    expect(exportFileName("设计 文档", "tdd")).toBe("tdd-设计-文档.md");
  });
  const passages = [
    {
      block_id: "b1",
      section: "Goals",
      text: "GOAL-1 — outcome:\nNo lost orders",
    },
  ];
  it("cited shows a passage by its section and the start of its text", () => {
    expect(cited("b1", passages)).toBe(
      "Goals: GOAL-1 — outcome: No lost orders",
    );
    expect(cited("b1", passages, 10)).toBe("Goals: GOAL-1 — o…");
  });
  it("cited falls back to the id", () => {
    expect(cited("b9", passages)).toBe("b9");
  });
});

describe("typeName", () => {
  it("names a type as the page does", () => {
    expect(typeName("low-level-tdd")).toBe("low-level TDD");
    expect(typeName("frd")).toBe("FRD");
    expect(typeName("prd")).toBe("PRD");
  });
  it("keeps a type that is no abbreviation in lower case", () => {
    expect(typeName("plan")).toBe("plan");
    expect(typeName("integration-plan")).toBe("integration plan");
  });
});

describe("recordsTable", () => {
  it("records table renders", () => {
    const subs = [
      { name: "name", many: false },
      { name: "witnesses", many: true },
      { name: "seal", many: false },
    ];
    const records = [
      {
        name: "hold_bridge",
        witnesses: ["HERO-AB-001", "HERO-AB-002"],
        seal: "WAX",
      },
      { name: "pay_toll", witnesses: null, seal: null },
    ];
    expect(recordsTable(records, subs)).toEqual({
      columns: ["name", "witnesses", "seal"],
      rows: [
        ["hold_bridge", "HERO-AB-001, HERO-AB-002", "WAX"],
        ["pay_toll", "", ""],
      ],
    });
    expect(recordsTable(null, subs).rows).toEqual([]);
  });
});

describe("fieldLabel", () => {
  it("sets the words apart and starts with a capital", () => {
    expect(fieldLabel("owns_data")).toBe("Owns data");
    expect(fieldLabel("choice")).toBe("Choice");
    expect(fieldLabel("")).toBe("");
  });

  it("writes an abbreviation in capitals", () => {
    expect(fieldLabel("nfr_fit")).toBe("NFR fit");
    expect(fieldLabel("nfrs")).toBe("NFRs");
    expect(fieldLabel("parent_tdd")).toBe("Parent TDD");
  });
});
