import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { DomainTable } from "./DomainTable";

const domains = [
  { name: "auth", definition: "Sign-in.", active: true, decisions: 3 },
  { name: "old", definition: "Gone.", active: false, decisions: 1 },
];
const html = renderToStaticMarkup(
  DomainTable({ domains, busy: false, onEdit: () => {} }),
);

describe("DomainTable", () => {
  it("lists every domain with its definition and count, and Edit the definition on each", () => {
    expect(html).toContain("Sign-in.");
    expect(html).toContain('data-label="Decisions">3<');
    expect(html.match(/Edit the definition/g)).toHaveLength(2);
  });

  it("marks an inactive domain as plain muted text", () => {
    expect(html).toContain('<span class="sys-meta">not active</span>');
    expect(html.match(/not active/g)).toHaveLength(1);
  });
});
