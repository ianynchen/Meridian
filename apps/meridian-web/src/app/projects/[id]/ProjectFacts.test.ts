import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { ProjectProgress } from "@/lib/progress";
import { reopened, SystemValue } from "./ProjectFacts";

const text = (system: ProjectProgress["system"]) =>
  renderToStaticMarkup(
    createElement(SystemValue, { system, tddId: "t" }),
  ).replace(/<[^>]*>/g, "");

describe("SystemValue", () => {
  const chosen = { id: "s", name: "Orders", source: "chosen" as const };
  it("says who gave the system", () => {
    expect(text({ ...chosen, missing: null })).toBe(
      "Orders chosen by you; the TDD confirms it",
    );
    expect(text({ ...chosen, source: "tdd", missing: null })).toBe(
      "Orders; the TDD names this system",
    );
  });
  it("says that the TDD names a system that Systems does not have", () => {
    expect(text({ ...chosen, missing: "Shop" })).toBe(
      "Orders chosen by you; the TDD names Shop, which is not in Systems",
    );
    expect(
      text({ id: null, name: null, source: "none", missing: "Shop" }),
    ).toBe("Not known yet; the TDD names Shop, which is not in Systems");
    expect(text({ id: null, name: null, source: "none", missing: null })).toBe(
      "Not known yet",
    );
  });
});

describe("reopened", () => {
  it("names Resume development only when the development is paused", () => {
    expect(reopened(true)).toContain("Resume development");
    expect(reopened(false)).toBe("The project is open again.");
  });
});
