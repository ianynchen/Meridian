import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { UseExistingForm } from "./UseExistingForm";

const domains = [
  { name: "auth", definition: "Sign-in.", active: true, decisions: 1 },
  { name: "web", definition: "The portal.", active: true, decisions: 0 },
];
const html = (list = domains) =>
  renderToStaticMarkup(
    createElement(UseExistingForm, {
      domains: list,
      busy: false,
      error: "",
      onSubmit: () => {},
      onCancel: () => {},
    }),
  );

describe("UseExistingForm", () => {
  it("lists the domains and shows the definition of the first as muted text", () => {
    const out = html();
    expect(out).toContain('<option value="auth"');
    expect(out).toContain('<option value="web"');
    expect(out).toContain("Sign-in.");
    expect(out).toContain("Use this domain");
    expect(out).toContain("Cancel");
  });

  it("cannot submit with no active domain", () => {
    expect(html([])).toMatch(/<button type="submit" disabled=""/);
  });
});
