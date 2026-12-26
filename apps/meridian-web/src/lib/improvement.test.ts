import { describe, expect, it } from "vitest";
import {
  announcement,
  automaticHeld,
  caseName,
  changesByItself,
  comparisonOf,
  decisionText,
  evolveState,
  type Improvement,
  outcomeText,
  type PromptVersion,
  partName,
  type Readiness,
  reasonsOf,
  timeText,
  versionSource,
  versionsHeld,
} from "./improvement";

const readiness = (over: Partial<Readiness> = {}): Readiness => ({
  ready: false,
  reviews: 6,
  needed: 10,
  bad: 3,
  rounds: 12,
  running: null,
  offer: null,
  automatic: false,
  ...over,
});
const at = (step: "learn" | "repeat" | "check", round = 4) =>
  readiness({ running: { step, round, rounds: 12 } });

describe("evolveState", () => {
  it.each([
    ["too few reviews", readiness(), "off", "6 of 10 reviews"],
    [
      "too few reviews and no bad result",
      readiness({ bad: 0 }),
      "off",
      "6 of 10 reviews",
    ],
    [
      "enough reviews, none bad",
      readiness({ reviews: 12, bad: 0 }),
      "off",
      "no bad results",
    ],
    [
      "ready",
      readiness({ ready: true, reviews: 12 }),
      "ready",
      "12 new reviews",
    ],
    [
      "ready with one",
      readiness({ ready: true, reviews: 1, needed: 1 }),
      "ready",
      "1 new review",
    ],
    ["learning", at("learn"), "running", "Round 4 of 12"],
    ["the first reviews", at("learn", 0), "running", "Starting"],
    ["repeating", at("repeat", 12), "running", "Repeat"],
    ["checking", at("check", 12), "running", "Final check"],
    [
      "a new text waits, and no review has a bad result",
      readiness({ reviews: 12, bad: 0, offer: "i1" }),
      "offer",
      "Check new prompt",
    ],
  ])("%s", (_, given, kind, words) =>
    expect(evolveState(given)).toEqual({ kind, words }),
  );
});

describe("announcement", () => {
  const off = evolveState(readiness());
  const ready = evolveState(readiness({ ready: true, reviews: 12 }));
  const running = evolveState(at("learn"));
  it("says a change of the state", () => {
    expect(announcement(off, ready)).toBe("Evolve is on: 12 new reviews.");
    expect(announcement(ready, off)).toBe("Evolve is off: 6 of 10 reviews.");
    expect(announcement(ready, running)).toBe(
      "The review prompt is evolving now.",
    );
    expect(announcement(running, off)).toBe("The improvement ended.");
    expect(announcement(running, ready)).toBe("The improvement ended.");
  });
  it("says that a new text waits, also when the improvement just ended", () => {
    const offer = evolveState(readiness({ offer: "i1" }));
    expect(announcement(running, offer)).toBe("A new text waits for you.");
    expect(announcement(off, offer)).toBe("A new text waits for you.");
    expect(announcement(offer, off)).toBe("Evolve is off: 6 of 10 reviews.");
  });
  it("does not say each round, or the state of a page that just opened", () => {
    expect(announcement(running, evolveState(at("check")))).toBe("");
    expect(announcement(null, ready)).toBe("");
  });
});

it("the state changes by itself while one runs, and with an automatic start", () => {
  expect(changesByItself(readiness())).toBe(false);
  expect(changesByItself(at("learn"))).toBe(true);
  expect(changesByItself(readiness({ automatic: true }))).toBe(true);
});

describe("timeText", () => {
  it.each([
    [1, "about 1.5 hours"],
    [5, "about 2 hours"],
    [12, "about 3 hours"],
    [50, "about 8.5 hours"],
  ])("%d rounds: %s", (rounds, words) => expect(timeText(rounds)).toBe(words));
});

const counts = (bad: number, over = {}) => ({
  runs: 10,
  findings: 6,
  useful: 3,
  bad,
  not_asked: 0,
  defects_found: 2,
  refused: 0,
  score: 0.5,
  ...over,
});
const checked: Improvement["report"]["checked"] = [
  {
    case: "import-prd",
    use: "learn",
    defects: 4,
    old: counts(5, { defects_found: 3 }),
    new: counts(1, { defects_found: 2.5 }),
  },
  {
    case: "order-tracker",
    use: "check",
    defects: 5,
    old: counts(4, { score: 0.4 }),
    new: counts(2, { score: 0.6, findings: 7 }),
  },
  {
    case: "shift-swap-prd",
    use: "check",
    defects: 0,
    old: counts(2, { score: 0.6, defects_found: 0 }),
    new: counts(1, { score: 0.7, defects_found: 0 }),
  },
];
const verdict = (
  outcome: "clearly-better" | "smaller-gain" | "no-gain-shown",
  reasons: string[] = [],
) => ({ outcome, reasons, fewer_bad: 0.52, p_value: 0.01 });
const improvement = (
  over: Partial<Improvement> = {},
  report: Partial<Improvement["report"]> = {},
): Improvement => ({
  id: "i1",
  state: "ended",
  rounds: 12,
  started_by: "human:you",
  started_at: "2026-12-25T14:05:00Z",
  ended_at: "2026-12-25T15:35:00Z",
  start_texts: {},
  best_texts: null,
  outcome: null,
  error: null,
  decision: null,
  decided_at: null,
  decision_reason: null,
  version: null,
  report: {
    step: "check",
    round: 12,
    rounds: 12,
    reviews: 90,
    cost_usd: null,
    tried: [],
    best: 1,
    checked: [],
    verdict: null,
    ...report,
  },
  ...over,
});

describe("outcomeText", () => {
  const running = (step: "learn" | "repeat" | "check", round = 4) =>
    outcomeText(improvement({ state: "running" }, { step, round }));
  it("says what a running one does", () => {
    expect(running("learn", 0)).toBe(
      "Starting: Meridian reviews the documents with the current text.",
    );
    expect(running("learn")).toBe(
      "Round 4 of 12: an agent writes a new text and Meridian tests it.",
    );
    expect(running("repeat")).toBe(
      "Repeat: Meridian tests the best texts again, because one good score can be luck.",
    );
    expect(running("check")).toBe(
      "Final check: Meridian compares the best new text with the current text.",
    );
  });
  it.each([
    [
      "clearly-better" as const,
      "The new text is clearly better: 52% fewer bad findings.",
    ],
    ["smaller-gain" as const, "The new text is better, but the gain is small."],
    [
      "no-gain-shown" as const,
      "No gain shown: Meridian keeps the current text.",
    ],
  ])("ended: %s", (outcome, words) =>
    expect(
      outcomeText(improvement({ outcome }, { verdict: verdict(outcome) })),
    ).toBe(words),
  );
  it("says that it failed or was stopped, and that nothing changed", () => {
    expect(outcomeText(improvement({ state: "failed", error: "x" }))).toBe(
      "The improvement failed. The prompt did not change.",
    );
    expect(outcomeText(improvement({ state: "stopped" }))).toBe(
      "The improvement was stopped. The prompt did not change.",
    );
  });
});

describe("the owner's decision", () => {
  const decided_at = "2026-12-27T12:00:00Z";
  it("is the version of an approved text, or the reason of a refusal", () => {
    expect(decisionText(improvement())).toBe("");
    expect(
      decisionText(
        improvement({ decision: "approved", decided_at, version: 12 }),
      ),
    ).toBe("Approved 27 Dec: version 12.");
    expect(
      decisionText(
        improvement({
          decision: "refused",
          decided_at,
          decision_reason: "It invents a value.",
        }),
      ),
    ).toBe("Refused: It invents a value.");
  });
});

describe("the versions", () => {
  const version = (over: Partial<PromptVersion> = {}): PromptVersion => ({
    version: 12,
    improvement_id: "i1",
    in_use: false,
    usable: true,
    decided_by: "human:you",
    decided_at: "2026-12-27T12:00:00Z",
    ...over,
  });
  it("come from an improvement or from the file", () => {
    expect(versionSource(version(), [improvement()])).toBe(
      "improvement of 25 Dec, approved 27 Dec",
    );
    expect(
      versionSource(version({ improvement_id: null, decided_at: null }), []),
    ).toBe("the file of Meridian");
  });
  it("cannot change while an improvement runs or a new text waits", () => {
    expect(versionsHeld(readiness())).toBe("");
    expect(versionsHeld(at("learn"))).toContain("when the improvement ends");
    expect(versionsHeld(readiness({ offer: "i1" }))).toContain(
      "Approve or refuse",
    );
  });
});

it("an automatic start waits for the owner after one that failed or was stopped", () => {
  const automatic = readiness({ automatic: true });
  const failed = improvement({ state: "failed" });
  expect(automaticHeld(automatic, failed)).toBe(true);
  expect(automaticHeld(automatic, improvement({ state: "stopped" }))).toBe(
    true,
  );
  expect(automaticHeld(automatic, improvement())).toBe(false);
  expect(automaticHeld(readiness(), failed)).toBe(false);
});

describe("reasonsOf", () => {
  it("has the reasons of the verdict, or the error", () => {
    expect(
      reasonsOf(
        improvement({}, { verdict: verdict("no-gain-shown", ["A.", "B."]) }),
      ),
    ).toEqual(["A.", "B."]);
    expect(
      reasonsOf(improvement({ state: "failed", error: "usage limit" })),
    ).toEqual(["usage limit"]);
    expect(reasonsOf(improvement({ state: "stopped" }))).toEqual([]);
  });
});

describe("comparisonOf", () => {
  const { groups, total } = comparisonOf(checked);
  it("puts the check documents first and shows the current and the new number", () => {
    expect(groups.map((g) => [g.use, g.rows.map((r) => r.name)])).toEqual([
      ["check", ["Order tracker", "Shift swap PRD"]],
      ["learn", ["Import PRD"]],
    ]);
    expect(groups[0].rows[0]).toEqual({
      name: "Order tracker",
      bad: ["4.0", "2.0"],
      defects: ["2.0", "2.0"],
      known: 5,
      findings: ["6.0", "7.0"],
      score: ["0.40", "0.60"],
    });
  });
  it("totals what the result counts: known defects on all, the rest on the check documents", () =>
    expect(total).toEqual({
      name: "Total",
      bad: ["6.0", "3.0"],
      defects: ["5.0", "4.5"],
      known: 9,
      findings: ["12.0", "13.0"],
      score: ["0.50", "0.65"],
    }));
});

it("names the documents and the parts of the prompt", () => {
  expect(caseName("import-frd")).toBe("Import FRD");
  expect(caseName("real-tdd")).toBe("Your TDD");
  expect(caseName("real-learning-tdd")).toBe("Your TDD (learning)");
  expect(partName("review-find.md")).toBe("What to look for");
  expect(partName("other.md")).toBe("other.md");
});
