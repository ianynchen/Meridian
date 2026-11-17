import { describe, expect, it } from "vitest";
import { documentTree } from "./documentTree";

describe("documentTree", () => {
  it("lists a TDD under its FRD under its PRD, with depths", () => {
    const docs = [
      { id: "tdd", parent_id: "frd" },
      { id: "prd2", parent_id: null },
      { id: "frd", parent_id: "prd" },
      { id: "prd", parent_id: null },
    ];
    expect(documentTree(docs).map((n) => [n.document.id, n.depth])).toEqual([
      ["prd2", 0],
      ["prd", 0],
      ["frd", 1],
      ["tdd", 2],
    ]);
  });
});
