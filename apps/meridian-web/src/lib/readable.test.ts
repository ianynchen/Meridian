import { describe, expect, it } from "vitest";
import { readable } from "./readable";

describe("readable", () => {
  it("drops the block-id markers and keeps the text", () => {
    const md = "<!-- mdid:h1 -->\n# Title\n\n<!-- mdid:b2 -->\nSome text.\n";
    expect(readable(md)).toBe("# Title\n\nSome text.\n");
  });
});
