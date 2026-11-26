import { describe, expect, it } from "vitest";
import { evidenceLine } from "./evidence";

describe("evidenceLine", () => {
  it("is empty before a review checked evidence", () => {
    expect(evidenceLine(null)).toBe("");
  });
  it("gives the commit, the date and each count", () => {
    const line = evidenceLine({
      commit: "c3d4e5f0123456789",
      sources: 1,
      checked_at: "2026-11-26T10:00:00Z",
      current: 14,
      changed_true: 2,
      findings: 1,
    });
    expect(line).toBe(
      "Evidence checked at c3d4e5f on 2026-11-26: 14 current, 2 changed and still true, 1 finding",
    );
  });
  it("names the count of sources when it checked more than one commit", () => {
    const line = evidenceLine({
      commit: null,
      sources: 2,
      checked_at: "2026-11-26T10:00:00Z",
      current: 3,
      changed_true: 0,
      findings: 2,
    });
    expect(line).toBe(
      "Evidence checked in 2 sources on 2026-11-26: 3 current, 0 changed and still true, 2 findings",
    );
  });
});
