import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { Readiness } from "../lib/improvement";
import { EvolveGroup, shownState } from "./Evolve";
import { EvolvePanel } from "./EvolvePanel";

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
const header = (over?: Partial<Readiness>) =>
  renderToStaticMarkup(createElement(EvolveGroup, { r: readiness(over) }));
const button = (html: string) => html.match(/<button[^>]*>/)?.[0] ?? "";

describe("the header", () => {
  it("not ready: the button is off, and the words beside it are its reason", () => {
    const html = header();
    const id = /aria-describedby="([^"]+)"/.exec(button(html))?.[1];
    expect(button(html)).toContain('aria-disabled="true"');
    expect(html).toContain(`<span id="${id}">6 of 10 reviews</span>`);
  });
  it("ready: the button is on, and says that it opens something", () => {
    const html = header({ ready: true, reviews: 12 });
    expect(button(html)).toContain('aria-expanded="false"');
    expect(button(html)).not.toContain("aria-disabled");
    expect(html).toContain("12 new reviews");
  });
  it("running: the progress and the tag are in the place of the button", () => {
    const html = header({ running: { step: "learn", round: 4, rounds: 12 } });
    expect(button(html)).toBe("");
    expect(html).toContain("Round 4 of 12");
    expect(html).toContain('<span class="tag work">evolving</span>');
  });
  it("a new text waits: one link in the place of the button", () => {
    const html = header({ ready: false, reviews: 12, bad: 0, offer: "i1" });
    expect(button(html)).toBe("");
    expect(html.match(/<a /g)).toHaveLength(1);
    expect(html).toMatch(/<a class="you" href="\/prompts">.*Check new prompt/);
    expect(html).not.toContain("no bad results");
  });
  it("a failed read hides the state, but not a text that waits", () => {
    const offer = readiness({ offer: "i1" });
    expect(shownState(readiness(), "")).toEqual(readiness());
    expect(shownState(readiness({ ready: true }), "no network")).toBeNull();
    expect(shownState(offer, "no network")).toBe(offer);
    expect(shownState(undefined, "")).toBeNull();
  });
  it("after a failed read: nothing to see, and the status line stays", () => {
    const html = renderToStaticMarkup(createElement(EvolveGroup, { r: null }));
    expect(html).toBe(
      '<div class="evolve"><span class="sr-only" role="status"></span></div>',
    );
  });
  it("the words always open the page", () => {
    for (const html of [header(), header({ ready: true })])
      expect(html).toContain('href="/prompts"');
  });
});

describe("the panel", () => {
  const panel = (busy: boolean, error = "") =>
    renderToStaticMarkup(
      createElement(EvolvePanel, {
        id: "p",
        r: readiness({ ready: true, reviews: 12, bad: 5 }),
        busy,
        error,
        onStart: () => {},
        onLeave: () => {},
      }),
    );
  it("says what a start costs, and links to the settings", () => {
    const html = panel(false);
    expect(html).toContain("Evolve the review prompt?");
    expect(html).toContain(
      "<dt>New reviews</dt><dd>12, with 5 bad results</dd>",
    );
    expect(html).toContain("<dt>Rounds</dt><dd>12</dd>");
    expect(html).toContain("<dt>Time</dt><dd>about 2 hours</dd>");
    expect(html).toContain('href="/settings#improvement"');
  });
  it("shows why a start was refused, and is off while it sends", () => {
    expect(panel(false, "An improvement runs already")).toContain(
      '<p role="alert">An improvement runs already</p>',
    );
    expect(button(panel(true))).toContain('aria-disabled="true"');
    expect(button(panel(false))).not.toContain("aria-disabled");
  });
});
