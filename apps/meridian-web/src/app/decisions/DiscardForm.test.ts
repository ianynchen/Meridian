import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { DiscardForm } from "./DiscardForm";

const html = (over: Record<string, unknown> = {}) =>
  renderToStaticMarkup(
    DiscardForm({
      reason: "",
      busy: false,
      error: "",
      onReason: () => {},
      onFirst: () => {},
      onDiscard: () => {},
      onCancel: () => {},
      ...over,
    }),
  );
const discardOff = (out: string) =>
  /<button[^>]*disabled=""[^>]*>Discard</.test(out);

describe("DiscardForm", () => {
  it("says what Discard does and has a labelled required Reason field", () => {
    const out = html();
    expect(out).toContain("Discard this decision");
    expect(out).toContain(
      "The decision goes out of force and goes to no agent run. This cannot be undone.",
    );
    expect(out).toMatch(/<label[^>]*for="discard-reason"[^>]*>Reason<\/label>/);
    expect(out).toMatch(
      /<textarea(?=[^>]*id="discard-reason")(?=[^>]*required)/,
    );
    expect(out).toContain("Cancel");
  });
  it("Discard is off for a blank reason or while busy; on for a text", () => {
    expect(discardOff(html({ reason: "  " }))).toBe(true);
    expect(discardOff(html({ reason: "Wrong", busy: true }))).toBe(true);
    expect(discardOff(html({ reason: "Wrong" }))).toBe(false);
  });
  it("shows the error in role=alert", () => {
    expect(html({ error: "Give a reason." })).toContain(
      'role="alert">Give a reason.',
    );
    expect(html()).not.toContain("alert");
  });
});
