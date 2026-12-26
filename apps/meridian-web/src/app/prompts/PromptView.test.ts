import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type {
  Improvement,
  Prompt,
  PromptVersion,
  Readiness,
} from "../../lib/improvement";
import { PromptView } from "./PromptView";

const readiness = (over: Partial<Readiness> = {}): Readiness => ({
  ready: false,
  reviews: 3,
  needed: 10,
  bad: 1,
  rounds: 12,
  running: null,
  offer: null,
  automatic: false,
  ...over,
});
const improvement = (over: Partial<Improvement> = {}): Improvement => ({
  id: "i1",
  state: "ended",
  rounds: 12,
  started_by: "human:you",
  started_at: "2026-12-26T12:00:00Z",
  ended_at: "2026-12-26T14:00:00Z",
  start_texts: {},
  best_texts: null,
  outcome: "clearly-better",
  error: null,
  decision: null,
  decided_at: null,
  decision_reason: null,
  version: null,
  report: {
    step: "check",
    round: 12,
    rounds: 12,
    reviews: 204,
    cost_usd: null,
    tried: [],
    best: 1,
    checked: [],
    verdict: {
      outcome: "clearly-better",
      reasons: [],
      fewer_bad: 0.9,
      p_value: 0.001,
    },
  },
  ...over,
});
const version = (over: Partial<PromptVersion> = {}): PromptVersion => ({
  version: 12,
  improvement_id: "i1",
  in_use: true,
  usable: true,
  decided_by: "human:you",
  decided_at: "2026-12-27T12:00:00Z",
  ...over,
});
const file = (over: Partial<PromptVersion> = {}) =>
  version({
    version: 11,
    improvement_id: null,
    in_use: false,
    decided_by: null,
    decided_at: null,
    ...over,
  });
const approved = improvement({
  decision: "approved",
  decided_at: "2026-12-27T12:00:00Z",
  version: 12,
});
const page = (over: Partial<Prompt> = {}) =>
  renderToStaticMarkup(
    createElement(PromptView, {
      onKept: () => {},
      prompt: {
        version: 12,
        readiness: readiness(),
        improvements: [approved],
        versions: [version(), file()],
        left: false,
        ...over,
      },
    }),
  );
const count = (html: string, what: string) => html.split(what).length - 1;

describe("a new text that waits", () => {
  const waits = (over: Partial<Prompt> = {}) =>
    page({
      version: 11,
      readiness: readiness({ offer: "i1" }),
      improvements: [improvement()],
      versions: [file({ in_use: true })],
      ...over,
    });
  it("is first, says so, and has the two answers", () => {
    const html = waits();
    expect(html).toMatch(
      /New text <span class="tag you">waits for you<\/span>/,
    );
    expect(html).toContain("90% fewer bad findings.");
    expect(html).toMatch(/>Approve<\/button>.*>Refuse<\/button>/);
    expect(html).not.toContain("Newest improvement");
  });
  it("is an older one after the newest was refused, and none is lost", () => {
    const refused = improvement({
      id: "i2",
      started_at: "2026-12-28T12:00:00Z",
      decision: "refused",
      decision_reason: "Too long.",
    });
    const html = waits({ improvements: [refused, improvement()] });
    expect(html).toContain("New text");
    expect(html).toMatch(/Other improvements.*28 Dec/);
  });
  it("holds the versions, and says it one time", () => {
    const html = waits({
      improvements: [improvement(), improvement({ ...approved, id: "i0" })],
      versions: [
        version({ version: 13, improvement_id: "i9" }),
        version({ improvement_id: "i0", in_use: false }),
        file(),
      ],
    });
    expect(html).not.toContain("Use this version");
    expect(count(html, "Approve or refuse the new text first")).toBe(1);
  });
});

describe("the versions", () => {
  it("show which one is in use and where each comes from", () => {
    const html = page();
    expect(html).toContain("version 12, from the improvement of 26 Dec");
    expect(html).toMatch(
      /12 <span class="tag none">in use<\/span>.*improvement of 26 Dec, approved 27 Dec.*the file of Meridian/,
    );
    expect(count(html, "Use this version")).toBe(1);
    expect(html).toContain("Approved 27 Dec: version 12.");
  });
  it("after an update: the file is in use, with the same number as an older text", () => {
    const html = page({
      left: true,
      versions: [
        version({ in_use: false, usable: false }),
        file({ version: 12, in_use: true }),
      ],
    });
    expect(html).toContain("version 12, the file of Meridian");
    expect(html).toContain(
      "Meridian was updated, so its own text is in use again. The next improvement tries your text first.",
    );
    expect(count(html, "Meridian’s file has changed since")).toBe(1);
    expect(html).not.toContain("Use this version");
    expect(count(html, "in use</span>")).toBe(1);
  });
  it("after an update the owner can keep the file, also while one runs", () => {
    const keep = /<button type="button">Keep Meridian’s text<\/button>/;
    const running = { step: "learn" as const, round: 1, rounds: 12 };
    expect(page({ left: true })).toMatch(keep);
    expect(page({ left: true, readiness: readiness({ running }) })).toMatch(
      keep,
    );
    expect(page({ left: false })).not.toMatch(keep);
  });
  it("cannot change while an improvement runs", () => {
    const html = page({
      readiness: readiness({
        running: { step: "learn", round: 1, rounds: 12 },
      }),
    });
    expect(html).not.toContain("Use this version");
    expect(html).toContain("when the improvement ends");
  });
});

it("a folded improvement says what the owner decided", () => {
  const refused = improvement({ id: "i0", decision: "refused" });
  const html = page({
    improvements: [improvement({ id: "i3" }), approved, refused],
  });
  expect(html).toContain("fewer bad findings. Approved: version 12.");
  expect(html).toContain("fewer bad findings. Refused.");
});

describe("the start", () => {
  it("is manual or automatic, and Evolve works for both", () => {
    const none = { improvements: [], versions: [file({ in_use: true })] };
    expect(page(none)).toContain("you can press “Evolve”");
    const html = page({
      ...none,
      readiness: readiness({ automatic: true }),
    });
    expect(html).toContain("<dt>Start</dt><dd>automatic</dd>");
    expect(html).toContain("starts by itself");
    expect(html).toContain("You can also press “Evolve”");
  });
  it("automatic: says that a failed one waits for the owner", () => {
    const failed = improvement({ state: "failed", error: "usage limit" });
    const said = "does not start by itself after one that failed";
    const automatic = readiness({ automatic: true });
    expect(page({ improvements: [failed], readiness: automatic })).toContain(
      said,
    );
    expect(page({ improvements: [failed] })).not.toContain(said);
  });
  it("names Evolve after a failed one only when it can be pressed", () => {
    const held = (ready: boolean) =>
      page({
        improvements: [improvement({ state: "failed", error: "usage limit" })],
        readiness: readiness({ automatic: true, ready }),
      });
    expect(held(true)).toContain("Press “Evolve” when you want it.");
    expect(held(false)).not.toContain("Press “Evolve”");
  });
});
