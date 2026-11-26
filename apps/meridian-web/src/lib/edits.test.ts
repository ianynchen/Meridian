import { describe, expect, it } from "vitest";
import {
  addRow,
  fieldsToText,
  idsOf,
  recordsToRows,
  removeRow,
  rowsToRecords,
  textToFields,
  toggled,
} from "./edits";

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
  const subs = [
    { name: "name", many: false },
    { name: "witnesses", many: true },
  ];
  it("edit adds and removes a row", () => {
    const rows = recordsToRows(
      [{ name: "hold_bridge", witnesses: ["HERO-AB-001", "HERO-AB-002"] }],
      subs,
    );
    expect(rows).toEqual([
      { name: "hold_bridge", witnesses: "HERO-AB-001, HERO-AB-002" },
    ]);
    const added = addRow(rows, subs);
    expect(added).toEqual([...rows, { name: "", witnesses: "" }]);
    added[1] = { name: " pay_toll ", witnesses: "" };
    expect(rowsToRecords(added, subs)).toEqual([
      { name: "hold_bridge", witnesses: ["HERO-AB-001", "HERO-AB-002"] },
      { name: "pay_toll", witnesses: null },
    ]);
    expect(rowsToRecords(removeRow(added, 0), subs)).toEqual([
      { name: "pay_toll", witnesses: null },
    ]);
  });
});
