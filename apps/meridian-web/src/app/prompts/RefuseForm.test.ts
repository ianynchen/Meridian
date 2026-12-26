import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { RefuseForm } from "./RefuseForm";

const html = (over: Partial<Parameters<typeof RefuseForm>[0]> = {}) =>
  renderToStaticMarkup(
    RefuseForm({
      reason: "",
      busy: false,
      error: "",
      onReason: () => {},
      onRefuse: () => {},
      onCancel: () => {},
      ...over,
    }),
  );
const refuse = (out: string) =>
  /<button[^>]*type="submit"[^>]*>/.exec(out)?.[0];

describe("RefuseForm", () => {
  it("has a labelled reason with the limit of the API", () => {
    const out = html();
    expect(out).toMatch(/<label[^>]*for="refuse-reason"[^>]*>Reason<\/label>/);
    expect(out).toMatch(
      /<textarea(?=[^>]*id="refuse-reason")(?=[^>]*maxLength="2000")/i,
    );
  });
  it("Refuse is off for a blank reason, and keeps the focus while it sends", () => {
    expect(refuse(html({ reason: "  " }))).toContain(' disabled=""');
    expect(refuse(html({ reason: "Too long." }))).not.toContain("disabled");
    const busy = refuse(html({ reason: "Too long.", busy: true }));
    expect(busy).toContain('aria-disabled="true"');
    expect(busy).not.toContain(' disabled=""');
  });
  it("shows why it was refused", () =>
    expect(html({ error: "Too late" })).toContain('role="alert">Too late'));
});
