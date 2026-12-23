import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { Statement } from "../../lib/revision";
import { checkbox } from "./checkbox.testing";
import { NewDecisionForm } from "./NewDecisionForm";

const state: Statement = {
  outcome: "Write the test first.",
  scenario: "Code changes.",
  reasoning: "It proves the intent.",
  applies: ["e"],
  readers: ["design", "code"],
  domain: "web",
};
const form = (props: Record<string, unknown> = {}) =>
  NewDecisionForm({
    state,
    scopes: [
      { id: "e", kind: "everything", name: "everything", confirmed: true },
      { id: "m1", kind: "module", name: "worker", confirmed: true },
    ],
    domains: [
      { name: "architecture", definition: "", active: true, decisions: 0 },
      { name: "web", definition: "", active: true, decisions: 0 },
    ],
    stop: null,
    busy: false,
    error: "",
    onChange: () => {},
    onFirst: () => {},
    onSubmit: () => {},
    onCancel: () => {},
    ...props,
  });
const html = (props?: Record<string, unknown>) =>
  renderToStaticMarkup(form(props));

describe("NewDecisionForm", () => {
  it("has the six fields, in order, and no relation", () => {
    const out = html();
    const at = [
      ">Decision</label>",
      ">Context</label>",
      ">Reasoning</label>",
      "Applies to",
      "Who reads it",
      ">Domain</label>",
    ].map((label) => out.indexOf(label));
    expect(at).not.toContain(-1);
    expect(at).toEqual([...at].sort((a, b) => a - b));
    expect(out).not.toContain('type="radio"');
    expect(out).toContain('<option value="web" selected="">web</option>');
  });
  it("carries out Everything and the readers, and keeps the texts", () => {
    const got: Statement[] = [];
    const tree = form({ onChange: (s: Statement) => got.push(s) });
    checkbox(tree, "Everything").press();
    checkbox(tree, "Code").press();
    expect(got).toEqual([
      { ...state, applies: [] },
      { ...state, readers: ["design"] },
    ]);
  });
  it("Record is off with the reason, which describes the button", () => {
    const out = html({ stop: "Select who reads it." });
    const id = out.match(/id="([^"]+)"[^>]*>Select who reads it\.</)?.[1];
    expect(id).toBeTruthy();
    expect(out).toMatch(
      new RegExp(
        `<button(?=[^>]*disabled="")(?=[^>]*aria-describedby="${id}")[^>]*>Record<`,
      ),
    );
    expect(html()).not.toMatch(/<button[^>]*disabled=""[^>]*>Record</);
  });
  it("a refusal shows in role=alert and the entries stay", () => {
    const out = html({ error: "This decision is recorded already." });
    expect(out).toContain('role="alert">This decision is recorded already.');
    for (const text of [state.outcome, state.scenario, state.reasoning])
      expect(out).toContain(`>${text}</textarea>`);
    expect(out).toMatch(/checked=""[^>]*\/> ?Everything/);
    expect(html()).not.toContain("alert");
  });
  it("while the request runs: Record keeps the focus and takes no second press", () => {
    let sent = 0;
    const submit = (props: Record<string, unknown>) =>
      form({ ...props, onSubmit: () => sent++ }).props.onSubmit({
        preventDefault: () => {},
      });
    submit({ busy: true });
    submit({ stop: "Select who reads it." });
    expect(sent).toBe(0);
    submit({});
    expect(sent).toBe(1);
    const out = html({ busy: true });
    expect(out).toMatch(/<button[^>]*aria-disabled="true"[^>]*>Record</);
    expect(out).not.toMatch(/<button[^>]* disabled=""[^>]*>Record</);
    expect(out.match(/<textarea[^>]*readOnly=""/gi)).toHaveLength(3);
  });
  it("with no active domain: a line with a link to Domains, and no select", () => {
    const out = html({ domains: [], state: { ...state, domain: "" } });
    expect(out).toContain('<a href="/decisions/domains">Domains</a>');
    expect(out).not.toContain("<select");
    expect(html()).not.toContain('href="/decisions/domains"');
  });
});
