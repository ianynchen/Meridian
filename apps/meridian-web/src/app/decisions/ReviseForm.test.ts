import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { RevisionState } from "../../lib/revision";
import { checkbox } from "./checkbox.testing";
import { ReviseForm } from "./ReviseForm";

const state: RevisionState = {
  outcome: "Retry 3 times.",
  scenario: "A call fails.",
  reasoning: "One rule.",
  relation: "replaces",
  part: "",
  applies: ["m1"],
  readers: ["design"],
  domain: "web",
};
const form = (
  over: Partial<RevisionState> = {},
  props: Record<string, unknown> = {},
) =>
  ReviseForm({
    state: { ...state, ...over },
    scopes: [
      { id: "e", kind: "everything", name: "everything", confirmed: true },
      { id: "s1", kind: "system", name: "api", confirmed: true },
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
    onRelation: () => {},
    onFirst: () => {},
    onSubmit: () => {},
    onCancel: () => {},
    ...props,
  });
const html = (...args: Parameters<typeof form>) =>
  renderToStaticMarkup(form(...args));

describe("ReviseForm", () => {
  it("has a labelled field for each text, with its value", () => {
    const out = html();
    for (const [label, value] of [
      ["Decision", state.outcome],
      ["Context", state.scenario],
      ["Reasoning", state.reasoning],
    ]) {
      const id = out.match(
        new RegExp(`<label[^>]*for="([^"]+)"[^>]*>${label}</label>`),
      )?.[1];
      expect(out).toMatch(
        new RegExp(`<textarea(?=[^>]*id="${id}")[^>]*>${value}</textarea>`),
      );
    }
  });
  it("offers the three relations; the chosen one is checked", () => {
    const out = html({ relation: "supplements" });
    expect(out.match(/type="radio"/g)).toHaveLength(3);
    expect(out).toMatch(/checked=""[^>]*\/> ?Supplements</);
    for (const label of ["Replaces", "Replaces a part"])
      expect(out).toContain(`${label}</label>`);
  });
  it("asks for the part only of a partial replacement", () => {
    expect(html({ relation: "partially_replaces", part: "the count" })).toMatch(
      /<label[^>]*>Which part<input[^>]*value="the count"/,
    );
    expect(html()).not.toContain("Which part");
  });
  it("says what each relation does", () => {
    expect(html()).toContain("It replaces this one at once.");
    expect(html({ relation: "partially_replaces" })).toContain(
      "The rest of this one stays in force.",
    );
    expect(html({ relation: "supplements" })).toContain(
      "This one stays in force.",
    );
  });
  it("shows the scope, the readers and the domain", () => {
    const out = html();
    expect(out).toMatch(/checked=""[^>]*\/> ?worker/);
    expect(out).not.toMatch(/checked=""[^>]*\/> ?api/);
    expect(out).toMatch(/checked=""[^>]*\/> ?Design/);
    expect(out).not.toMatch(/checked=""[^>]*\/> ?Code/);
    expect(out).toContain('<option value="web" selected="">web</option>');
  });
  it("carries out Everything and the readers, and keeps the texts", () => {
    const got: RevisionState[] = [];
    const tree = form({}, { onChange: (s: RevisionState) => got.push(s) });
    checkbox(tree, "Everything").press();
    checkbox(tree, "Code").press();
    expect(got).toEqual([
      { ...state, applies: ["e"] },
      { ...state, readers: ["design", "code"] },
    ]);
  });
  it("is off with the reason, which describes the button", () => {
    const out = html({}, { stop: "The text is the same as now." });
    expect(out).toMatch(/id="revise-stop"[^>]*>The text is the same as now\.</);
    expect(out).toMatch(
      /<button(?=[^>]*disabled="")(?=[^>]*aria-describedby="revise-stop")[^>]*>Change</,
    );
    expect(html()).not.toMatch(/<button[^>]*disabled=""[^>]*>Change</);
  });
  it("while the request runs: Change keeps the focus and takes no second press", () => {
    let sent = 0;
    const submit = (props: Record<string, unknown>) =>
      form({}, { ...props, onSubmit: () => sent++ }).props.onSubmit({
        preventDefault: () => {},
      });
    submit({ busy: true });
    submit({ stop: "The text is the same as now." });
    expect(sent).toBe(0);
    submit({});
    expect(sent).toBe(1);
    const out = html({}, { busy: true });
    expect(out).toMatch(/<button[^>]*aria-disabled="true"[^>]*>Change</);
    expect(out).not.toMatch(/<button[^>]* disabled=""[^>]*>Change</);
    expect(out).toMatch(/<button[^>]* disabled=""[^>]*>Cancel</);
    expect(out.match(/<textarea[^>]*readOnly=""/gi)).toHaveLength(3);
  });
  it("shows a refusal in role=alert", () => {
    expect(html({}, { error: "The domain is not registered." })).toContain(
      'role="alert">The domain is not registered.',
    );
    expect(html()).not.toContain("alert");
  });
});
