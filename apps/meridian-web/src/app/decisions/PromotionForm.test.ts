import { isValidElement, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { components } from "@/lib/generated/api";
import { body, type FormState, initial } from "@/lib/promotion";
import { checkbox } from "./checkbox.testing";
import { PromotionForm } from "./PromotionForm";

type W = components["schemas"]["WaitingOut"];
type Entry = NonNullable<W["proposal"]>["applies"][number];
const everything: Entry = {
  id: "e",
  kind: "everything",
  name: "everything",
  confirmed: true,
};
const api: Entry = {
  id: "s1",
  kind: "system",
  name: "api",
  confirmed: true,
};
const worker: Entry = {
  id: "m1",
  kind: "module",
  name: "worker",
  confirmed: true,
};
const store: Entry = {
  id: "m2",
  kind: "module",
  name: "Store",
  confirmed: false,
};
const waits = (applies: Entry[]): W => ({
  ...w,
  proposal: { applies, relation: "new", part: null, target: null },
});
const target: components["schemas"]["RelationTargetOut"] = {
  decision_id: "t1",
  outcome: "Old rule",
  scenario: "",
  domain: "web",
  applies: [worker],
  readers: ["design"],
};
const w: W = {
  decision_id: "d1",
  item: "D-1",
  outcome: "Retry 3 times",
  scenario: "",
  document_id: "doc1",
  document: "Research",
  domain: "web",
  proposed_domain: null,
  domain_open: false,
  waits_for_design: false,
  proposal: null,
};
const state: FormState = {
  applies: ["s1"],
  readers: ["design", "code"],
  domain: "web",
  relation: "new",
  target: null,
  part: "",
};
const form = (over: Partial<Parameters<typeof PromotionForm>[0]> = {}) =>
  PromotionForm({
    w,
    domains: [
      { name: "software", definition: "", active: true, decisions: 0 },
      { name: "web", definition: "", active: true, decisions: 0 },
    ],
    scopes: [everything, api, worker],
    targets: [target],
    targetsError: "",
    onFirst: () => {},
    state,
    reason: "",
    busy: false,
    error: "",
    onChange: () => {},
    onReason: () => {},
    onPromote: () => {},
    onDecline: () => {},
    onCancel: () => {},
    ...over,
  });
const html = (...args: Parameters<typeof form>) =>
  renderToStaticMarkup(form(...args));

describe("PromotionForm", () => {
  it("checks the entries of the state and lists the four relations", () => {
    const out = html();
    expect(out).toMatch(/checked=""[^>]*\/> ?api/);
    expect(out).not.toMatch(/checked=""[^>]*\/> ?worker/);
    for (const t of ["New", "Replaces", "Partially replaces", "Supplements"])
      expect(out).toContain(t);
    expect(out).toContain('<option value="web" selected="">');
  });

  it("shows an unconfirmed module as a disabled checkbox with one hint and a link", () => {
    const out = html({ w: waits([api, store]) });
    expect(out).toMatch(
      /<input[^>]*type="checkbox"[^>]*disabled=""[^>]*\/> ?Store/,
    );
    expect(out).not.toMatch(/checked=""[^>]*disabled/);
    expect(out).not.toMatch(/disabled=""[^>]*checked=""/);
    expect(out).toContain("Proposed, but not confirmed yet. Confirm it in ");
    expect(out).toContain('<a href="/systems/modules">Systems, Modules</a>');
    expect(out).toContain("; then select it here.");
    expect(out.split("Proposed, but not confirmed yet").length).toBe(2);
    const two = html({
      w: waits([api, store, { ...store, id: "m3", name: "Web" }]),
    });
    expect(two.split("Proposed, but not confirmed yet").length).toBe(2);
  });

  it("shows no hint when every entry is confirmed", () => {
    const out = html({ w: waits([api, worker]) });
    expect(out).not.toContain("Proposed, but not confirmed yet");
    expect(out).not.toMatch(/type="checkbox"[^>]*disabled/);
  });

  it("names the waiting module in the side-by-side text", () => {
    const out = html({
      w: waits([api, store]),
      state: { ...state, relation: "replaces", target: "t1" },
    });
    expect(out).toContain(
      "applies to api, Store (waits for confirmation in Systems)",
    );
  });

  it("shows the two decisions side by side only for a relation that names one", () => {
    expect(html()).not.toContain("This decision");
    const out = html({
      state: { ...state, relation: "replaces", target: "t1" },
    });
    expect(out).toContain("This decision");
    expect(out).toContain("applies to api");
    expect(out).toContain("The decision that it replaces");
    expect(out).toContain("applies to worker · design only");
    expect(out).not.toContain("Which part");
    expect(
      html({
        state: { ...state, relation: "partially_replaces", target: "t1" },
      }),
    ).toContain("Which part");
  });

  it("says why Promote is off, and turns it off while the domain is open", () => {
    expect(html({ state: { ...state, applies: [] } })).toContain(
      "Select Everything, or at least one system or module.",
    );
    const out = html({
      w: { ...w, domain_open: true, proposed_domain: "compliance" },
    });
    expect(out).toContain("Waits for the domain <code>compliance</code>");
    expect(out).toContain("Open Domains");
    expect(out).toMatch(/<button type="submit" disabled=""[^>]*>Promote/);
  });

  it("turns Decline off while the reason is empty and shows an error", () => {
    expect(html()).toMatch(/<button type="submit" disabled=""[^>]*>Decline/);
    const out = html({ reason: "Not a decision", error: "Bad." });
    expect(out).not.toMatch(/disabled=""[^>]*>Decline/);
    expect(out).toContain('role="alert"');
  });

  it("keeps Decline in its own form: Enter in the reason cannot promote", () => {
    const [promote, decline] = html().split("</form>");
    expect(promote).toMatch(/<button type="submit"[^>]*>Promote/);
    expect(promote).not.toContain("Reason for declining");
    expect(decline).toContain("Reason for declining");
    expect(decline).toMatch(/<button type="submit" disabled=""[^>]*>Decline/);
    expect(html({ reason: "No" }).split("</form>")[1]).toMatch(
      /<button type="submit"[^d>]*>Decline/,
    );
  });

  it("shows the states of the targets", () => {
    const rel = { ...state, relation: "replaces" as const };
    expect(html({ state: rel, targets: null })).toContain(
      "Reading the decisions…",
    );
    expect(html({ state: rel, targets: [] })).toContain(
      "No decision to relate to.",
    );
    const bad = html({
      state: rel,
      targets: null,
      targetsError: "The decisions could not be read.",
    });
    expect(bad).toContain('role="alert">The decisions could not be read.');
    expect(bad).not.toContain("Reading the decisions…");
  });

  it("says what to do when there is no system or module, and names an empty side", () => {
    const out = html({ scopes: [everything] });
    expect(out).toContain("No systems or modules yet. Add one in");
    expect(out).toContain('<a href="/systems">Systems</a>');
    expect(
      checkbox(form({ scopes: [everything] }), "Everything").disabled,
    ).toBe(false);
    expect(html()).not.toContain("No systems or modules yet");
    expect(
      html({
        scopes: [everything, api],
        state: { ...state, applies: [], relation: "replaces", target: "t1" },
      }),
    ).toContain("applies to nothing yet");
  });

  it("sends no module when the person selects Everything over the proposal", () => {
    const row = waits([worker, { ...worker, id: "m9", name: "Web" }]);
    const scopes = [everything, worker, { ...worker, id: "m9", name: "Web" }];
    let s = initial(row, []);
    expect(s.applies).toEqual(["m1", "m9"]);
    const tree = form({
      w: row,
      scopes,
      state: s,
      onChange: (x) => {
        s = x;
      },
    });
    checkbox(tree, "Everything").press();
    expect(body(s, scopes)).toMatchObject({
      everything: true,
      systems: [],
      modules: [],
      readers: ["design", "code"],
    });
  });

  it("names no waiting module in the side-by-side text with Everything", () => {
    const out = html({
      w: waits([api, store]),
      state: { ...state, applies: ["e"], relation: "replaces", target: "t1" },
    });
    expect(out).toContain(">applies to everything<");
  });

  it("asks for the part while it is blank", () => {
    const out = html({
      state: { ...state, relation: "partially_replaces", target: "t1" },
    });
    expect(out).toContain("Name the part that is replaced.");
    expect(out).toContain("The decision that it replaces in part");
  });

  it("offers no Decline while the domain is open: the server answers 409", () => {
    const out = html({
      w: { ...w, domain_open: true, proposed_domain: "compliance" },
    });
    expect(out).not.toContain("Decline");
    expect(out).not.toContain("Reason for declining");
    expect(html()).toContain("Decline");
  });

  it("gives the focus to Everything, also with no system and an open domain", () => {
    const refs = (node: ReactNode, first: unknown): number => {
      if (Array.isArray(node))
        return node.reduce((n, c) => n + refs(c, first), 0);
      if (!isValidElement(node)) return 0;
      const p = node.props as { children?: ReactNode };
      // a part component (AppliesTo) holds some of the controls: read its output
      if (typeof node.type === "function")
        return refs((node.type as (props: unknown) => ReactNode)(p), first);
      return (
        ((node as { ref?: unknown }).ref === first ? 1 : 0) +
        refs(p.children, first)
      );
    };
    const first = () => {};
    const open = { ...w, domain_open: true, proposed_domain: "compliance" };
    const tree = (over: Record<string, unknown>) =>
      PromotionForm({
        w,
        domains: [],
        scopes: [everything],
        targets: [],
        targetsError: "",
        onFirst: first,
        state,
        reason: "",
        busy: false,
        error: "",
        onChange: () => {},
        onReason: () => {},
        onPromote: () => {},
        onDecline: () => {},
        onCancel: () => {},
        ...over,
      });
    expect(refs(tree({ w: open }), first)).toBe(1);
    expect(refs(tree({ w: open, scopes: [everything, api] }), first)).toBe(1);
    expect(refs(tree({}), first)).toBe(1);
    expect(refs(tree({ w: waits([store]) }), first)).toBe(1);
    expect(
      refs(tree({ w: waits([store]), scopes: [everything, api] }), first),
    ).toBe(1);
  });
});
