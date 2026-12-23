import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { components } from "@/lib/generated/api";
import { Relations } from "./Relations";

type R = components["schemas"]["RelationOut"];
const rel = (name: R["name"], over: Partial<R> = {}): R => ({
  name,
  decision_id: "d2",
  outcome: "Old rule",
  applies: [{ id: "s", kind: "system", name: "api", confirmed: true }],
  readers: ["design", "code"],
  state: "replaced",
  part: null,
  ...over,
});
const html = (r: R[]) => renderToStaticMarkup(Relations({ relations: r }));

describe("Relations", () => {
  it("names each relation", () => {
    const names: [R["name"], string][] = [
      ["replaces", "Replaces"],
      ["replaced_by", "Replaced by"],
      ["replaces_in_part", "Replaces in part"],
      ["replaced_in_part_by", "Replaced in part by"],
      ["supplements", "Supplements"],
      ["supplemented_by", "Supplemented by"],
    ];
    for (const [name, text] of names)
      expect(html([rel(name)])).toContain(`>${text}<`);
  });
  it("links the decision and shows where it applies and its state", () => {
    const out = html([rel("replaces")]);
    expect(out).toContain('<a href="/decisions/d2">Old rule</a>');
    expect(out).toContain("api");
    expect(out).toContain("replaced");
    for (const h of ["Relation", "Decision", "Applies to", "State"])
      expect(out).toContain(`>${h}</th>`);
  });
  it("shows the part under the relation name", () =>
    expect(html([rel("replaces_in_part", { part: "the timeout" })])).toContain(
      "the timeout",
    ));
  it("shows everything and the only reader", () =>
    expect(
      html([
        rel("replaces", {
          applies: [
            {
              id: "e",
              kind: "everything",
              name: "everything",
              confirmed: true,
            },
          ],
          readers: ["design"],
        }),
      ]),
    ).toContain(">everything · design only</td>"));
  it("says not pinned", () =>
    expect(html([rel("replaces", { applies: [] })])).toContain("not pinned"));
  it("is absent with no relation", () => expect(html([])).toBe(""));
});
