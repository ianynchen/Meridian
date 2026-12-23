import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { components } from "@/lib/generated/api";
import { Decision } from "./Decision";

type D = components["schemas"]["DecisionPageOut"];
const d: D = {
  decision_id: "d1",
  outcome: "Retry 3 times",
  scenario: "A call fails.",
  reasoning: "One rule.",
  options: [{ option: "No retry", why_not: "The user sees it." }],
  consequences: null,
  domain: "web",
  state: "promoted",
  in_force: true,
  recorded_at: "2026-12-19T10:00:00Z",
  applies: [{ id: "s", kind: "system", name: "api", confirmed: true }],
  readers: ["design", "code"],
  document_id: "doc1",
  document: "Research",
  item: "DD-04",
  relations: [],
  discarded: null,
};
const html = (
  over: Partial<D> = {},
  formOpen = false,
  ready = true,
  scopesError = false,
  more: { canRevise?: boolean; domainsError?: boolean } = {},
) =>
  renderToStaticMarkup(
    Decision({
      d: { ...d, ...over },
      formOpen,
      ready,
      scopesError,
      onChange: () => {},
      canRevise: true,
      domainsError: false,
      onRevise: () => {},
      reviseButton: { current: null },
      ...more,
      children: null,
    }),
  );

describe("Decision", () => {
  it("shows no Promoted fact for a short-term promoted record", () => {
    expect(html({ in_force: false, state: "promoted" })).not.toContain(
      "Promoted ",
    );
    expect(html({ in_force: false, state: "replaced" })).toContain(
      "Promoted 19 Dec",
    );
  });

  it("shows the head, the facts and the text", () => {
    const out = html();
    expect(out).toContain("Retry 3 times");
    expect(out).toContain('class="tag ok">promoted<');
    expect(out).toContain("api");
    expect(out).toContain("web");
    expect(out).toContain("Promoted 19 Dec");
    for (const t of ["Context", "Decision", "Reasoning", "Options not chosen"])
      expect(out).toContain(`>${t}</dt>`);
    expect(out).toContain("A call fails.");
    expect(out).toContain("No retry");
    expect(out).toContain("The user sees it.");
    expect(out).toContain(">Change what it applies to<");
  });
  it("links the document in From", () => {
    const out = html();
    expect(out).toContain('<a href="/documents/doc1">Research</a>');
    expect(out).toContain("DD-04");
  });
  it("shows no From without a document", () =>
    expect(html({ document_id: null })).not.toContain(">From</dt>"));
  it("shows no button when the decision is not in force", () => {
    const out = html({ in_force: false, state: "replaced" });
    expect(out).not.toContain("Change what it applies to");
    expect(out).toContain("Promoted 19 Dec");
    expect(out).toContain('class="tag none">replaced<');
  });
  it("shows everything and the only reader", () =>
    expect(
      html({
        applies: [
          { id: "e", kind: "everything", name: "everything", confirmed: true },
        ],
        readers: ["design"],
      }),
    ).toContain("</strong> everything · design only</span>"));
  it("says not pinned", () =>
    expect(html({ applies: [] })).toContain("not pinned"));
  it("shows no options row without options", () =>
    expect(html({ options: [] })).not.toContain("Options not chosen"));
  it("disables the button while the form is open", () =>
    expect(html({}, true)).toMatch(/<button[^>]*disabled=""[^>]*>Change what/));
  it("disables the button until the scopes are read", () =>
    expect(html({}, false, false)).toMatch(
      /<button[^>]*disabled=""[^>]*>Change what/,
    ));
  it("says why the button is off when the scopes could not be read", () => {
    const text = "The systems and modules could not be read. Reload the page.";
    expect(html({}, false, false, true)).toContain(`role="alert"> ${text}`);
    expect(html()).not.toContain("could not be read");
  });
  it("offers Change this decision next to it, only for a decision in force", () => {
    expect(html()).toMatch(
      /what it applies to<\/button>.*>Change this decision<\/button>/,
    );
    expect(html({ in_force: false, state: "replaced" })).not.toContain(
      "Change this decision",
    );
  });
  it("disables Change this decision while a form is open or its lists are not read", () => {
    const off = /<button[^>]*disabled=""[^>]*>Change this decision/;
    expect(html()).not.toMatch(off);
    expect(html({}, true)).toMatch(off);
    expect(html({}, false, true, false, { canRevise: false })).toMatch(off);
  });
  it("says that the domains could not be read", () => {
    const text = "The domains could not be read. Reload the page.";
    expect(html({}, false, true, false, { domainsError: true })).toContain(
      `role="alert"> ${text}`,
    );
    expect(html()).not.toContain(text);
  });
  it("shows each option in its own element", () => {
    const out = html({
      options: [
        { option: "A", why_not: "a" },
        { option: "B", why_not: "b" },
      ],
    });
    expect(out).toContain("<p>A: a</p>");
    expect(out).toContain("<p>B: b</p>");
  });
  it("shows a waiting decision as waiting, with no promoted date", () => {
    const out = html({ in_force: false, state: "waiting" });
    expect(out).toContain(">waiting<");
    expect(out).not.toContain("Promoted 19 Dec");
  });
  it("shows a discarded decision: the tag, the day, the reason; no Change button", () => {
    const out = html({
      in_force: false,
      state: "discarded",
      discarded: { at: "2026-12-22T09:00:00Z", reason: "It was wrong." },
    });
    expect(out).toContain(">discarded<");
    expect(out).toContain("Discarded 22 Dec");
    expect(out).toContain("Promoted 19 Dec");
    expect(out).toContain("Reason for the discard");
    expect(out).toContain("It was wrong.");
    expect(out).not.toContain("Change what it applies to");
  });
});
