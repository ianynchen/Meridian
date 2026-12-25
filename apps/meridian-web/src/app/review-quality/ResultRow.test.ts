import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { Result } from "../../lib/reviewQuality";
import { ResultRow } from "./ResultRow";

const r: Result = {
  id: "r1",
  view: "raised",
  document_id: "frd1",
  title: "Shop checkout",
  thread_id: "t1",
  thread_document_id: "prd1",
  note: "Who may pay?",
  topic: "The payer",
  reason: "The PRD names no payer.",
  quote: "A customer pays",
  need: "decision",
  document: "frd",
  form: "wrong-document",
  missed: null,
  threads: [],
  sure: false,
  corrected: null,
};
const html = (over: Partial<Result> = {}, parts = {}) =>
  renderToStaticMarkup(
    ResultRow({
      r: { ...r, ...over },
      touched: [],
      acts: [{ label: "Change", run: () => {} }],
      off: false,
      error: "",
      ...parts,
    }),
  );

describe("ResultRow", () => {
  it("shows the problem as a link, the answer, the reason, the quote and the document", () => {
    const out = html();
    expect(out).toContain('<a href="/documents/prd1#item-t1">The payer</a>');
    expect(out).toContain(
      "A decision is needed in the FRD. Raised in the wrong document.",
    );
    expect(out).toContain("Reason: The PRD names no payer.");
    expect(out).toContain("“A customer pays”");
    expect(out).toContain("From Shop checkout");
    expect(out).toContain('Change<span class="sr-only">: The payer</span>');
  });

  it("has the full item on request, closed at the start", () => {
    const out = html({ note: "Who may pay?\n\n- A clerk [evidence: a:1]" });
    expect(out).toMatch(/<details><summary>The item<span class="sr-only">/);
    expect(out).toMatch(/<p[^>]*>Who may pay\?\n\n- A clerk<\/p>/);
  });

  it("shows your answer first and the agent's after it", () => {
    const out = html({
      corrected: { need: "nothing", document: "frd", form: "wrong-document" },
    });
    expect(out).toMatch(/You: Nothing is needed\..*Agent: A decision is/);
  });

  it("says that you agree", () =>
    expect(
      html({
        corrected: {
          need: "decision",
          document: "frd",
          form: "wrong-document",
        },
      }),
    ).toContain("You agree with the agent."));

  it("a decision not asked: the question, and the items that touch it", () => {
    const out = html(
      {
        view: "not-asked",
        thread_id: null,
        thread_document_id: null,
        note: null,
        need: null,
        document: null,
        form: null,
        topic: "Must the mark stay?",
      },
      { touched: [r] },
    );
    expect(out).toContain("Must the mark stay?");
    expect(out).toContain('From <a href="/documents/frd1">Shop checkout</a>');
    expect(out).toContain(
      'Items that touch a part of it: <a href="/documents/prd1#item-t1">The payer</a>',
    );
    expect(out).not.toContain("is needed");
    expect(out).not.toContain("<details>");
  });

  it("a text for a later document: the quote and the type that owns it", () => {
    const out = html({
      view: "later-text",
      thread_id: null,
      thread_document_id: null,
      note: null,
      need: null,
      document: "tdd",
      form: null,
      topic: "",
    });
    expect(out).toContain("Belongs in the TDD.");
    expect(out.match(/A customer pays/g)).toHaveLength(2); // the text and the button's name
  });

  it("shows a refusal at the row; the acts are off while a form is open", () => {
    const out = html({}, { off: true, error: "No answer." });
    expect(out).toContain('<p role="alert">No answer.</p>');
    expect(out).toContain("disabled");
  });
});
