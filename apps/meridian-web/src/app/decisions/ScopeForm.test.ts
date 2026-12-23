import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { Choice } from "../../lib/applies";
import { checkbox } from "./checkbox.testing";
import { ScopeForm } from "./ScopeForm";

const scopes = [
  { id: "e", kind: "everything" as const, name: "everything", confirmed: true },
  { id: "s1", kind: "system" as const, name: "api", confirmed: true },
  { id: "m1", kind: "module" as const, name: "worker", confirmed: true },
];
const c = (
  applies: string[],
  readers: Choice["readers"] = ["design", "code"],
): Choice => ({ applies, readers });
const form = (over: Partial<Parameters<typeof ScopeForm>[0]> = {}) =>
  ScopeForm({
    scopes,
    current: c(["s1"]),
    choice: c(["s1"]),
    busy: false,
    error: "",
    onChoice: () => {},
    onFirst: () => {},
    onChange: () => {},
    onCancel: () => {},
    ...over,
  });
const html = (...args: Parameters<typeof form>) =>
  renderToStaticMarkup(form(...args));

describe("ScopeForm", () => {
  it("has the head, the hint and both buttons", () => {
    const out = html({ choice: c(["s1", "m1"]) });
    expect(out).toContain("Change what it applies to");
    expect(out).toContain(
      "Meridian records a new decision with the same text. It replaces this one.",
    );
    expect(out).toContain(">Change<");
    expect(out).toContain(">Cancel<");
  });
  it("checks the selected entries", () => {
    const out = html();
    expect(out).toMatch(/checked=""[^>]*\/> ?api/);
    expect(out).not.toMatch(/checked=""[^>]*\/> ?worker/);
  });
  it("disables Change for the same set", () =>
    expect(html()).toMatch(/<button[^>]*disabled=""[^>]*>Change</));
  it("disables Change for none", () =>
    expect(html({ choice: c([]) })).toMatch(
      /<button[^>]*disabled=""[^>]*>Change</,
    ));
  it("enables Change for a different set", () =>
    expect(html({ choice: c(["s1", "m1"]) })).not.toMatch(
      /<button[^>]*disabled=""[^>]*>Change</,
    ));
  it("a change of only the readers turns Change on", () => {
    let next = c(["s1"]);
    checkbox(form({ onChoice: (x) => (next = x) }), "Code").press();
    expect(next).toEqual(c(["s1"], ["design"]));
    expect(html({ choice: next })).not.toMatch(
      /<button[^>]*disabled=""[^>]*>Change</,
    );
  });
  it("says why it is off with no reader", () => {
    const out = html({ choice: c(["s1"], []) });
    expect(out).toContain("Select who reads it.");
    expect(out).toMatch(/<button[^>]*disabled=""[^>]*>Change</);
  });
  it("Everything clears and disables the others; cleared, they are available", () => {
    let next = c(["s1", "m1"]);
    const press = () =>
      checkbox(
        form({ choice: next, onChoice: (x) => (next = x) }),
        "Everything",
      ).press();
    const box = (label: string) => checkbox(form({ choice: next }), label);
    press();
    expect(next.applies).toEqual(["e"]);
    expect(box("Everything")).toMatchObject({ checked: true, disabled: false });
    for (const label of ["api", "worker"])
      expect(box(label)).toMatchObject({ checked: false, disabled: true });
    press();
    expect(next.applies).toEqual([]);
    for (const label of ["Everything", "api", "worker"])
      expect(box(label)).toMatchObject({ checked: false, disabled: false });
  });
  it("puts Everything first, with no kind", () =>
    expect(html()).toMatch(
      /<fieldset[^>]*><label><input[^>]*\/> ?Everything ?<\/label>/,
    ));
  it("says what each reader is", () => {
    const out = html({ choice: c(["s1"], ["design"]) });
    expect(out).toContain("Who reads it");
    expect(out).toContain("research, documents and their reviews");
    expect(out).toContain("coding runs and code reviews");
    expect(out).toContain("Plans read both.");
    expect(out).toMatch(/checked=""[^>]*\/> ?Design/);
    expect(out).not.toMatch(/checked=""[^>]*\/> ?Code/);
  });
  it("shows a refusal", () =>
    expect(
      html({ error: "A selected system or module is not registered." }),
    ).toContain('role="alert">A selected system or module is not registered.'));
  it("gives the ref of the first checkbox to onFirst, once", () => {
    const onFirst = () => {};
    const found: unknown[] = [];
    const walk = (n: unknown): void => {
      if (Array.isArray(n)) {
        n.forEach(walk);
        return;
      }
      if (!n || typeof n !== "object") return;
      const x = n as {
        ref?: unknown;
        type?: unknown;
        props?: { children?: unknown };
      };
      if (x.ref) found.push(x.ref);
      if (typeof x.type === "function")
        walk((x.type as (p: unknown) => unknown)(x.props));
      else walk(x.props?.children);
    };
    walk(form({ onFirst }));
    expect(found).toEqual([onFirst]);
  });
  it("disables Change and Cancel while the request runs", () => {
    const out = html({ choice: c(["s1", "m1"]), busy: true });
    expect(out).toMatch(/<button[^>]*disabled=""[^>]*>Change</);
    expect(out).toMatch(/<button[^>]*disabled=""[^>]*>Cancel</);
    expect(html({ choice: c(["s1", "m1"]) })).not.toMatch(
      /<button[^>]*disabled=""[^>]*>Cancel</,
    );
  });
  it("shows no unconfirmed rows or hint", () => {
    const out = html();
    expect(out).not.toContain("Proposed, but not confirmed");
    expect(out).not.toMatch(/type="checkbox"[^>]*disabled/);
  });
});

describe("ScopeForm domain", () => {
  const domains = [
    { name: "architecture", definition: "", active: true, decisions: 0 },
    { name: "security", definition: "", active: true, decisions: 0 },
  ];
  it("shows no domain select without domains", () =>
    expect(html()).not.toContain("<select"));
  it("shows a labelled select with the chosen domain", () => {
    const out = html({ domains, domain: "security", onDomain: () => {} });
    expect(out).toMatch(/<label[^>]*for="scope-domain"[^>]*>Domain<\/label>/);
    expect(out).toMatch(/<select[^>]*id="scope-domain"/);
    expect(out).toContain(
      '<option value="security" selected="">security</option>',
    );
  });
});

describe("ScopeForm texts", () => {
  it("takes the heading and the button as props", () => {
    const out = html({
      heading: "Choose what it applies to",
      submit: "Choose",
      choice: c(["m1"]),
    });
    expect(out).toContain("Choose what it applies to");
    expect(out).toContain(">Choose<");
    expect(out).not.toContain("Change what it applies to");
  });
});
