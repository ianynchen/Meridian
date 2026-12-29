import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { SystemFields } from "./SystemFields";

const html = (props: Partial<Parameters<typeof SystemFields>[0]> = {}) =>
  renderToStaticMarkup(
    SystemFields({
      systems: [{ id: "s1", name: "Shop" }],
      notRead: false,
      choice: "",
      onChoice: () => {},
      refusal: "",
      ...props,
    }),
  );

describe("SystemFields", () => {
  it("starts with Not known yet, then the systems, then a new one", () => {
    expect(
      [...html().matchAll(/<option[^>]*>([^<]*)</g)].map((m) => m[1]),
    ).toEqual(["Not known yet", "Shop", "New system…"]);
    expect(html()).toMatch(/<option value="" selected="">Not known yet/);
  });
  it("has the name field only while New system… is selected", () => {
    expect(html({ choice: "new" })).toContain('name="new_system"');
    expect(html()).not.toContain('name="new_system"');
    expect(html({ choice: "s1" })).not.toContain('name="new_system"');
  });
  it("shows a refusal at the name field", () => {
    const out = html({ choice: "new", refusal: "A system named Shop exists" });
    const id = out.match(/id="([^"]+)"[^>]*>A system named Shop exists/)?.[1];
    expect(id).toBeTruthy();
    expect(out).toMatch(
      new RegExp(
        `<input(?=[^>]*aria-invalid="true")(?=[^>]*aria-describedby="${id}")`,
      ),
    );
  });
  it("still has the two other choices when the systems cannot be read", () => {
    const out = html({ systems: [], notRead: true });
    expect(out).toContain("Not known yet");
    expect(out).toContain("New system…");
    expect(out).toContain("The list of systems could not be read.");
  });
});
