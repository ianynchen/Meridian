import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ScopeForm } from "./ScopeForm";

const scopes = [
  { id: "s1", kind: "system" as const, name: "api", confirmed: true },
  { id: "m1", kind: "module" as const, name: "worker", confirmed: true },
];
const html = (over: Record<string, unknown> = {}) =>
  renderToStaticMarkup(
    ScopeForm({
      scopes,
      current: ["s1"],
      selected: ["s1"],
      busy: false,
      error: "",
      onToggle: () => {},
      onFirst: () => {},
      onChange: () => {},
      onCancel: () => {},
      ...over,
    }),
  );

describe("ScopeForm", () => {
  it("has the head, the hint and both buttons", () => {
    const out = html({ selected: ["s1", "m1"] });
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
    expect(html({ selected: [] })).toMatch(
      /<button[^>]*disabled=""[^>]*>Change</,
    ));
  it("enables Change for a different set", () =>
    expect(html({ selected: ["s1", "m1"] })).not.toMatch(
      /<button[^>]*disabled=""[^>]*>Change</,
    ));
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
    walk(
      ScopeForm({
        scopes,
        current: ["s1"],
        selected: ["s1"],
        busy: false,
        error: "",
        onToggle: () => {},
        onFirst,
        onChange: () => {},
        onCancel: () => {},
      }),
    );
    expect(found).toEqual([onFirst]);
  });
  it("disables Change and Cancel while the request runs", () => {
    const out = html({ selected: ["s1", "m1"], busy: true });
    expect(out).toMatch(/<button[^>]*disabled=""[^>]*>Change</);
    expect(out).toMatch(/<button[^>]*disabled=""[^>]*>Cancel</);
    expect(html({ selected: ["s1", "m1"] })).not.toMatch(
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
    { name: "architecture", definition: "", active: true },
    { name: "security", definition: "", active: true },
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
      selected: ["m1"],
    });
    expect(out).toContain("Choose what it applies to");
    expect(out).toContain(">Choose<");
    expect(out).not.toContain("Change what it applies to");
  });
});
