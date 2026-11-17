import { describe, expect, it } from "vitest";
import { fieldsToText, textToFields } from "./edits";

describe("edits", () => {
  it("fieldsToText joins lists with ', ' and keeps other values as text", () => {
    expect(fieldsToText({ name: "A", tags: ["x", "y"], n: 3 })).toEqual({
      name: "A",
      tags: "x, y",
      n: "3",
    });
  });
  it("textToFields splits list fields on commas and trims", () => {
    expect(textToFields({ name: " A ", tags: "x, y ,z" }, ["tags"])).toEqual({
      name: " A ",
      tags: ["x", "y", "z"],
    });
  });
  it("textToFields drops empty list parts", () => {
    expect(textToFields({ tags: "x,, ," }, ["tags"])).toEqual({ tags: ["x"] });
  });
  it("textToFields sends null for an empty box, list or text", () => {
    // a null optional list shows as "" and must not come back as the text ""
    const text = fieldsToText({ name: "A", tags: null, note: null });
    expect(textToFields(text, ["tags"])).toEqual({
      name: "A",
      tags: null,
      note: null,
    });
  });
});
