import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { components } from "@/lib/generated/api";
import { ResearchDialog, researchChoice } from "./ResearchDialog";

type Check = components["schemas"]["ResearchCheckOut"];

const CHECK: Check = {
  run_id: "11111111-2222-3333-4444-555555555555",
  state: "succeeded",
  verdicts: [
    {
      subject: "features",
      verdict: "research",
      reason: "The brief names three comparable products to check.",
    },
    {
      subject: "domain",
      verdict: "research",
      reason: "Orders carry personal data.",
    },
    {
      subject: "pitfalls",
      verdict: "skip",
      reason: "The brief names no outside service.",
    },
  ],
  always: ["existing"],
  sources: ["app"],
  reason: null,
};

function box(html: string, name: string, value: string): string {
  const found = html.match(
    new RegExp(
      `<input type="checkbox"[^>]* name="${name}"[^>]* value="${value}"/>`,
    ),
  );
  expect(found, `${name} ${value}`).not.toBeNull();
  return found?.[0] ?? "";
}

describe("ResearchDialog", () => {
  const html = renderToStaticMarkup(
    createElement(ResearchDialog, {
      check: CHECK,
      sources: ["app", "lib"],
      busy: false,
      onConfirm: () => {},
      onClose: () => {},
    }),
  );

  it("renders the verdicts ticked as suggested", () => {
    expect(html).toContain(
      "The agent suggests research on features and domain, and to skip pitfalls.",
    );
    expect(box(html, "subject", "features")).toContain("checked");
    expect(box(html, "subject", "domain")).toContain("checked");
    expect(box(html, "subject", "pitfalls")).not.toContain("checked");
    expect(html).toContain("skip: The brief names no outside service.");
    // the reason is the description of its checkbox, for a screen reader
    const described = box(html, "subject", "pitfalls").match(
      /aria-describedby="([^"]+)"/,
    )?.[1];
    expect(described).toBeTruthy();
    expect(html).toMatch(
      new RegExp(
        `id="${described}"[^>]*>[^<]*skip: The brief names no outside service.`,
      ),
    );
    expect(html).toContain("existing — always runs");
    expect(box(html, "source", "app")).toContain("checked");
    expect(box(html, "source", "lib")).not.toContain("checked");
    expect(html).toContain('name="reason"');
    expect(html).toContain(">Confirm</button>");
    expect(html).toContain(">Close</button>");
  });

  it("confirm sends the ticked subjects, sources and reason", () => {
    const form = new FormData();
    form.append("subject", "features");
    form.append("subject", "pitfalls");
    form.append("source", "lib");
    form.append("reason", "Domain rules are known here.");
    expect(researchChoice(form)).toEqual({
      subjects: ["features", "pitfalls"],
      sources: ["lib"],
      reason: "Domain rules are known here.",
    });

    const empty = new FormData();
    empty.append("reason", "  ");
    expect(researchChoice(empty)).toEqual({
      subjects: [],
      sources: [],
      reason: null,
    });
  });
});

describe("the title", () => {
  const only = (verdict: string): Check => ({
    ...CHECK,
    verdicts: CHECK.verdicts.map((v) => ({ ...v, verdict })),
  });
  const title = (check: Check) =>
    renderToStaticMarkup(
      createElement(ResearchDialog, {
        check,
        sources: [],
        busy: false,
        onConfirm: () => {},
        onClose: () => {},
      }),
    );

  it("names only what the agent suggests", () => {
    expect(title(only("research"))).toContain(
      "The agent suggests research on features, domain and pitfalls.",
    );
    expect(title(only("skip"))).toContain(
      "The agent suggests to skip features, domain and pitfalls.",
    );
  });
});
