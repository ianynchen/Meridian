import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { DecisionFinding as Finding } from "@/lib/decisionResults";
import { DecisionFinding } from "./DecisionFinding";

const finding: Finding = {
  id: "f1",
  decision_id: "d1",
  outcome: "All remote calls retry 3 times",
  applies: [{ id: "s1", kind: "system", name: "Portolan", confirmed: true }],
  path: "store.py",
  line: 88,
  scenario: "It calls the store one time.",
  dispute: null,
  answer: null,
  waits: true,
  handed_over: null,
};
type Props = Parameters<typeof DecisionFinding>[0];
const html = (over: Partial<Finding> = {}, props: Partial<Props> = {}) =>
  renderToStaticMarkup(
    createElement(DecisionFinding, {
      f: { ...finding, ...over },
      why: null,
      off: false,
      sending: false,
      onSendBack: () => {},
      onDefer: () => {},
      ...props,
    }),
  );
const button = (out: string, name: string) =>
  out.match(new RegExp(`<button[^>]*>${name}`))?.[0];

describe("DecisionFinding", () => {
  it("shows the decision, what it applies to, the place and the difference", () => {
    const out = html();
    expect(out).toContain(
      '<a href="/decisions/d1">All remote calls retry 3 times</a>',
    );
    expect(out).toContain("applies to Portolan");
    expect(out).toContain("store.py:88");
    expect(out).toContain("It calls the store one time.");
  });
  it("shows the dispute and the answer under the difference", () => {
    const out = html({ dispute: "A retry hides it.", answer: "Not enough." });
    const at = ["one time.", "A retry hides it.", "Not enough."].map((t) =>
      out.indexOf(t),
    );
    expect(at).toEqual([...at].sort((a, b) => a - b));
    expect(at[0]).toBeGreaterThan(0);
    expect(html()).not.toContain("<dl");
  });
  it("shows why the other agent of an integration run has it", () => {
    expect(html({ handed_over: "The code is right." })).toContain(
      "Given to the other agent: The code is right.",
    );
    expect(html()).not.toContain("Given to");
  });
  it("offers the three acts", () => {
    const out = html();
    expect(button(out, "Send back to the coding run")).not.toContain(
      "disabled",
    );
    expect(button(out, "Defer with a reason")).not.toContain("disabled");
    expect(out).toMatch(
      /<a href="\/decisions\/d1\?change=1">Change the decision/,
    );
  });
  it("is off with the reason, which describes each act; the link stays", () => {
    const out = html({}, { why: "The agent works on this PR now." });
    const id = out.match(/id="([^"]+)">The agent works on this PR now\./)?.[1];
    expect(id).toBeTruthy();
    for (const name of ["Send back to the coding run", "Defer with a reason"]) {
      expect(button(out, name)).toContain('disabled=""');
      expect(button(out, name)).toContain(`aria-describedby="${id}"`);
    }
    expect(out).toMatch(
      new RegExp(`<a (?=[^>]*change=1)(?=[^>]*aria-describedby="${id}")`),
    );
  });
  it("is off while another panel is open, with no reason", () => {
    const out = html({}, { off: true });
    expect(button(out, "Defer with a reason")).toContain('disabled=""');
    expect(out).not.toContain("aria-describedby");
  });
});
