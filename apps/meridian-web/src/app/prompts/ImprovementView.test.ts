import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { Improvement } from "../../lib/improvement";
import { ImprovementView } from "./ImprovementView";

const counts = (bad: number) => ({
  runs: 10,
  findings: 6,
  useful: 3,
  bad,
  not_asked: 0,
  defects_found: 2,
  refused: 0,
  score: 0.5,
});
const START = { "review-find.md": "Read all.", "review-worth.md": "Same." };
const tried: Improvement["report"]["tried"] = [
  { why: "", scores: { "import-prd": 0.5 }, repeated: 0.51 },
  { why: "It was too long.", scores: { "import-prd": 0.75 }, repeated: 0.7 },
  { why: "It has examples.", scores: {}, repeated: null },
];
const checked = [
  {
    case: "order-tracker",
    use: "check" as const,
    defects: 5,
    old: counts(4),
    new: counts(2),
  },
];
type Report = Improvement["report"];
const view = (over: Partial<Improvement>, report: Partial<Report> = {}) =>
  renderToStaticMarkup(
    createElement(ImprovementView, {
      one: {
        id: "i1",
        state: "ended",
        rounds: 12,
        started_by: "human:you",
        started_at: "2026-12-25T14:05:00Z",
        ended_at: "2026-12-25T15:35:00Z",
        start_texts: START,
        best_texts: null,
        outcome: null,
        error: null,
        decision: null,
        decided_at: null,
        decision_reason: null,
        version: null,
        report: {
          step: "learn",
          round: 4,
          rounds: 12,
          reviews: 9,
          cost_usd: null,
          tried,
          best: null,
          checked: [],
          verdict: null,
          ...report,
        },
        ...over,
      },
    }),
  );
const better = { ...START, "review-find.md": "Read each part." };

describe("ImprovementView", () => {
  it("running: the step, the texts tried, and no comparison yet", () => {
    const html = view({ state: "running", ended_at: null });
    expect(html).toContain("Round 4 of 12");
    expect(html).toContain("It was too long.");
    expect(html).toContain("0.75");
    expect(html).toContain("not reviewed yet");
    expect(html).not.toContain("Changed text");
    expect(html).not.toContain("Order tracker");
  });
  it("a better text: the numbers of both, the change and the reasons", () => {
    const html = view(
      { best_texts: better },
      {
        best: 1,
        checked,
        verdict: {
          outcome: "smaller-gain",
          reasons: ["It had 20% fewer."],
          fewer_bad: 0.2,
          p_value: 0.01,
        },
      },
    );
    expect(html).toContain("the gain is small.");
    expect(html).toContain("It had 20% fewer.");
    expect(html).toContain("Order tracker");
    expect(html).toMatch(/<del>.*all<\/del>/);
    expect(html).toMatch(/<ins>.*each part<\/ins>/);
    expect(html).toContain("No change: What is worth a finding.");
  });
  it("the total has a row of its own above it, which says what it counts", () => {
    const html = view({ best_texts: better }, { best: 1, checked });
    expect(html).toMatch(
      /What the result counts <span>[^<]*known defects of all documents[^<]*<\/span><\/th><\/tr><tr><th scope="row">Total/,
    );
  });
  it("a document with no known defects has no count of them", () => {
    const none = { ...checked[0], case: "shift-swap-prd", defects: 0 };
    const html = view({ best_texts: better }, { best: 1, checked: [none] });
    expect(html).toContain("no known defects");
    expect(html).not.toContain("of 0");
  });
  it("no better text: no comparison and no change", () => {
    const html = view(
      { best_texts: START },
      {
        best: 0,
        verdict: {
          outcome: "no-gain-shown",
          reasons: ["No new text had a better average score."],
          fewer_bad: 0,
          p_value: 1,
        },
      },
    );
    expect(html).toContain("No gain shown");
    expect(html).toContain("No new text had a better average score.");
    expect(html).not.toContain("Changed text");
  });
  it("failed and stopped: the reason, and what was tried stays", () => {
    const failed = view({ state: "failed", error: "usage limit reached" });
    expect(failed).toContain("The improvement failed.");
    expect(failed).toContain("usage limit reached");
    expect(failed).toContain("It was too long.");
    expect(view({ state: "stopped" })).toContain(
      "The improvement was stopped.",
    );
  });
  it("shows the decision of the owner, and none before it", () => {
    const refused = view({
      decision: "refused",
      decided_at: "2026-12-27T12:00:00Z",
      decision_reason: "It invents a value.",
    });
    expect(refused).toContain("Refused: It invents a value.");
    expect(view({})).not.toContain("Refused");
  });
});
