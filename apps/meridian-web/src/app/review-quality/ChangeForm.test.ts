import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { Answers } from "../../lib/reviewQuality";
import { ChangeForm } from "./ChangeForm";

const html = (state: Answers) =>
  renderToStaticMarkup(
    ChangeForm({
      state,
      busy: false,
      error: "",
      onChange: () => {},
      onFirst: () => {},
      onSubmit: () => {},
      onCancel: () => {},
    }),
  );

describe("ChangeForm", () => {
  it("asks an item's three answers, each with a label", () => {
    const out = html({ need: "decision", document: "frd", form: "good" });
    for (const label of [
      "What is needed",
      "In which document",
      "How it was raised",
    ])
      expect(out).toMatch(
        new RegExp(`<label[^>]*for="[^"]+">${label}</label>`),
      );
    expect(out).toContain('<option value="frd" selected="">FRD</option>');
  });

  it("asks only what is needed when that is nothing", () => {
    const out = html({ need: "nothing", document: "frd", form: "good" });
    expect(out).toContain("What is needed");
    expect(out).not.toContain("In which document");
  });

  it("a missed result has its own answers", () => {
    const out = html({ missed: "came-later" });
    expect(out).not.toContain("What is needed");
    expect(out).toContain('value="came-later" selected=""');
    for (const words of ["The review missed it", "It is not a problem"])
      expect(out).toContain(words);
  });
});
