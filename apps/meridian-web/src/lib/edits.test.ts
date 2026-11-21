import { describe, expect, it } from "vitest";
import { fieldsToText, idsOf, textToFields, toggled } from "./edits";

describe("edits", () => {
  it("fieldsToText writes a list one entry per line and keeps other values as text", () => {
    expect(fieldsToText({ name: "A", tags: ["x", "y"], n: 3 })).toEqual({
      name: "A",
      tags: "x\ny",
      n: "3",
    });
  });
  it("textToFields splits list fields on lines and trims", () => {
    expect(textToFields({ name: " A ", tags: "x\n y \nz" }, ["tags"])).toEqual({
      name: " A ",
      tags: ["x", "y", "z"],
    });
  });
  it("a list entry with a comma comes back as one entry", () => {
    const fields = { evidence: ["runner.py:12, class Runner", "store.py"] };
    expect(textToFields(fieldsToText(fields), ["evidence"])).toEqual(fields);
  });
  it("textToFields drops empty list parts", () => {
    expect(textToFields({ tags: "x\n\n \n" }, ["tags"])).toEqual({
      tags: ["x"],
    });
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
  const shaped = {
    requirement: "REQ-A-001",
    criterion: {
      shape: "behavioural",
      given: "g",
      when: "w",
      // biome-ignore lint/suspicious/noThenProperty: `then` is a real acceptance-criterion field
      then: "t",
    },
  };
  it("fieldsToText writes a shape field as lines, shape first", () => {
    expect(fieldsToText(shaped, ["criterion"])).toEqual({
      requirement: "REQ-A-001",
      criterion: "shape: behavioural\ngiven: g\nwhen: w\nthen: t",
    });
  });
  it("textToFields parses shape lines back to an object", () => {
    const text = fieldsToText(shaped, ["criterion"]);
    expect(textToFields(text, [], ["criterion"])).toEqual(shaped);
  });
  it("textToFields refuses a shape line without ': '", () => {
    expect(() =>
      textToFields(
        { criterion: "shape: behavioural\ngiven g" },
        [],
        ["criterion"],
      ),
    ).toThrow(/given g/);
  });
  it("toggled adds and removes an id in a many field's text", () => {
    expect(toggled("a\nb", "c", true, true)).toBe("a\nb\nc");
    expect(toggled("a\nb\nc", "b", false, true)).toBe("a\nc");
    expect(idsOf("a\nc")).toEqual(["a", "c"]);
  });
  it("toggled keeps one id in a single field", () => {
    expect(toggled("a", "b", true, false)).toBe("b");
    expect(toggled("b", "b", false, false)).toBe("");
  });
});
