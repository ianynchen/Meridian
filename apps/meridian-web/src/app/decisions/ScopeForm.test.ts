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
  it("gives one ref to the first checkbox", () => {
    const refs: unknown[] = [];
    const el = ScopeForm({
      scopes,
      current: ["s1"],
      selected: ["s1"],
      busy: false,
      error: "",
      onToggle: () => {},
      onFirst: (e: HTMLElement | null) => refs.push(e),
      onChange: () => {},
      onCancel: () => {},
    });
    const seen: unknown[] = [];
    const walk = (n: unknown): void => {
      if (!n || typeof n !== "object") return;
      const x = n as {
        ref?: unknown;
        props?: { children?: unknown };
        type?: unknown;
      };
      if (x.ref) seen.push(x.ref);
      if (typeof x.type === "function")
        walk((x.type as (p: unknown) => unknown)(x.props));
      else [x.props?.children].flat(9).forEach(walk);
    };
    walk(el);
    expect(seen.length).toBe(1);
  });
});
