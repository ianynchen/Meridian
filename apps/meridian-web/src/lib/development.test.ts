import { describe, expect, it } from "vitest";
import {
  codingLine,
  gapHref,
  polls,
  prHref,
  showDevColumn,
  skipLine,
  startLines,
  startText,
  statusLine,
  tierOff,
} from "./development";
import type { components } from "./generated/api";

type View = components["schemas"]["DevelopmentOut"];
type Row = components["schemas"]["DevelopmentRunOut"];
type Start = components["schemas"]["StartCheckOut"];
type Queue = components["schemas"]["QueueOut"];
type Entry = components["schemas"]["QueueEntryOut"];

const row = (r: Partial<Row>): Row => ({
  plan_id: "p",
  component: "COMP-ORD",
  work_order: "WO-ORD-01",
  title: "Order totals in the store",
  wave: 1,
  run_id: null,
  state: null,
  tag: { kind: "none", text: "not started", why: null },
  again: null,
  gap_document_id: null,
  gap_thread_id: null,
  started_at: null,
  commits: 0,
  pr_url: null,
  skip_check: false,
  ...r,
});

const view = (runs: Row[], v: Partial<View> = {}): View => ({
  start: { wave: 1, on: true, why: null },
  started_from: null,
  paused: false,
  running: 0,
  waiting: 0,
  parallel: 2,
  needs: [],
  starts: [],
  runs,
  ...v,
});

const start = (s: Partial<Start>): Start => ({
  repo_id: "r",
  repo: "shop",
  state: "red",
  text: "shop does not start on main (abc1234): exit 1",
  check_id: "c",
  output: "",
  ended_at: null,
  branch: "main",
  ...s,
});

const entry = (work_order: string, tier: Entry["tier"]): Entry => ({
  plan_id: "p",
  component: "COMP-ORD",
  component_name: "Orders API",
  work_order,
  title: work_order,
  needs: [],
  moved: false,
  earlier: null,
  later: null,
  tier,
  tier_reason: null,
  tier_set: false,
});

const queue = (waves: Entry[][]): Queue =>
  ({
    waves: waves.map((entries, i) => ({ wave: i + 1, entries })),
  }) as Queue;

describe("startLines", () => {
  it("counts each tier of the work orders that the start runs, small first", () => {
    const v = view(
      [
        row({ work_order: "WO-1", wave: 2 }),
        row({ work_order: "WO-2", wave: 2 }),
        row({ work_order: "WO-3", wave: 2 }),
        row({ work_order: "WO-9", wave: 3 }),
      ],
      { start: { wave: 2, on: true, why: null } },
    );
    const q = queue([
      [],
      [
        entry("WO-1", "complex"),
        entry("WO-2", "small"),
        entry("WO-3", "small"),
      ],
      [entry("WO-9", "standard")],
    ]);
    expect(startLines(v, q)).toEqual({
      title: "Start wave 2?",
      lead: "3 work orders start: 2 small, 1 complex.",
    });
  });

  it("leaves out the work orders built by hand, each one with a run and a complete one", () => {
    const v = view([
      row({ work_order: "WO-1" }),
      row({
        work_order: "IWO-1",
        component: "integration",
        tag: { kind: "none", text: "not built yet", why: "built by hand: x" },
      }),
      row({
        work_order: "WO-2",
        run_id: "r",
        state: "coding",
        tag: { kind: "work", text: "coding", why: "small" },
      }),
      row({
        work_order: "WO-3",
        tag: { kind: "ok", text: "done outside Meridian", why: null },
      }),
      row({
        work_order: "WO-4",
        run_id: "r4",
        state: "closed",
        tag: { kind: "none", text: "closed", why: null },
      }),
    ]);
    const q = queue([
      [
        entry("WO-1", "standard"),
        entry("IWO-1", null),
        entry("WO-2", "small"),
        entry("WO-3", "small"),
        entry("WO-4", "standard"),
      ],
    ]);
    expect(startLines(v, q).lead).toBe("1 work order starts: 1 standard.");
  });

  it("counts an integration work order that an agent builds as standard", () => {
    const v = view([row({ work_order: "IWO-1", component: "integration" })]);
    expect(startLines(v, queue([[entry("IWO-1", null)]])).lead).toBe(
      "1 work order starts: 1 standard.",
    );
  });

  it("says one work order in the singular", () => {
    const v = view([row({ work_order: "WO-1" })]);
    expect(startLines(v, queue([[entry("WO-1", "small")]])).lead).toBe(
      "1 work order starts: 1 small.",
    );
  });
});

describe("statusLine", () => {
  it("is empty before the first start", () => {
    expect(statusLine(view([]))).toBe("");
  });

  it("gives the slots in use and the runs that wait for one", () => {
    expect(
      statusLine(view([], { started_from: 1, running: 2, waiting: 1 })),
    ).toBe(
      "2 of 2 running, 1 waiting for a slot. A slot is free again when a run ends.",
    );
  });

  it("gives the slots only when no run waits", () => {
    expect(statusLine(view([], { started_from: 1, running: 1 }))).toBe(
      "1 of 2 running.",
    );
  });

  it("says first that development is paused", () => {
    expect(
      statusLine(
        view([], { started_from: 1, paused: true, running: 1, waiting: 2 }),
      ),
    ).toBe(
      "Development is paused. 1 of 2 running, 2 waiting for a slot. A slot is free again when a run ends.",
    );
  });
});

describe("polls", () => {
  it("reads again while a run codes or waits, and stops when none does", () => {
    expect(polls(view([row({ state: "coding" })]))).toBe(true);
    expect(polls(view([row({ state: "waiting" })]))).toBe(true);
    expect(polls(view([row({ state: "merged" }), row({ state: null })]))).toBe(
      false,
    );
    for (const state of [
      "review",
      "fixing",
      "gate",
      "pr_review",
      "pr_brief",
      "pr_decisions",
    ] as const)
      expect(polls(view([row({ state })]))).toBe(true);
    expect(polls(view([row({ state: "coded" })]))).toBe(true);
    expect(polls(view([row({ state: "pr_open" })]))).toBe(false);
    expect(polls(null)).toBe(false);
  });
});

describe("showDevColumn", () => {
  it("shows the column when a run exists", () => {
    expect(showDevColumn(view([row({})]))).toBe(false);
    expect(showDevColumn(view([row({}), row({ run_id: "r" })]))).toBe(true);
    expect(showDevColumn(null)).toBe(false);
  });
});

describe("tierOff", () => {
  it("is off while the work order has a run that is not merged or closed", () => {
    const v = view([
      row({ work_order: "WO-1", run_id: "a", state: "stopped" }),
      row({ work_order: "WO-2", run_id: "b", state: "merged" }),
      row({ work_order: "WO-3", run_id: "c", state: "closed" }),
      row({ work_order: "WO-4" }),
    ]);
    expect(tierOff(v, entry("WO-1", "small"))).toBe("The run has started");
    expect(tierOff(v, entry("WO-2", "small"))).toBeNull();
    expect(tierOff(v, entry("WO-3", "small"))).toBeNull();
    expect(tierOff(v, entry("WO-4", "small"))).toBeNull();
    expect(tierOff(null, entry("WO-1", "small"))).toBeNull();
  });
});

describe("codingLine", () => {
  const now = Date.parse("2026-12-10T10:12:40Z");
  const coding = (r: Partial<Row>) =>
    row({
      run_id: "r",
      state: "coding",
      tag: { kind: "work", text: "coding", why: "small · haiku" },
      started_at: "2026-12-10T10:00:00Z",
      ...r,
    });

  it("gives the tier, the profile and the minutes of the session", () => {
    expect(codingLine(coding({}), now)).toBe("small · haiku · 12 min");
  });

  it("puts the commits after the minutes", () => {
    expect(codingLine(coding({ commits: 1 }), now)).toBe(
      "small · haiku · 12 min · 1 commit",
    );
    expect(codingLine(coding({ commits: 3 }), now)).toBe(
      "small · haiku · 12 min · 3 commits",
    );
  });

  it("says 0 min in the first minute and with a clock a little behind", () => {
    expect(
      codingLine(coding({ started_at: "2026-12-10T10:12:50Z" }), now),
    ).toBe("small · haiku · 0 min");
  });

  it("gives the minutes of a fixing run too", () => {
    const fixing = row({
      run_id: "r",
      state: "fixing",
      tag: { kind: "work", text: "fixing", why: "round 2 of 5 · standard" },
      started_at: "2026-12-10T10:00:00Z",
    });
    expect(codingLine(fixing, now)).toBe("round 2 of 5 · standard · 12 min");
  });

  it("gives the API's line alone for a run that does not code", () => {
    expect(
      codingLine(
        row({
          tag: { kind: "work", text: "coded", why: "waits for the review" },
        }),
        now,
      ),
    ).toBe("waits for the review");
    expect(codingLine(row({}), now)).toBeNull();
  });
});

describe("gapHref", () => {
  it("links to the item on the low-level TDD page", () => {
    expect(
      gapHref(row({ gap_document_id: "doc", gap_thread_id: "thread" })),
    ).toBe("/documents/doc#item-thread");
    expect(gapHref(row({}))).toBeNull();
  });
});

describe("prHref", () => {
  it("links a run with an open PR to it and no other run", () => {
    const url = "https://github.com/acme/api/pull/7";
    expect(prHref(row({ state: "pr_open", pr_url: url }))).toBe(url);
    for (const state of ["pr_review", "pr_brief", "pr_decisions"] as const)
      expect(prHref(row({ state, pr_url: url }))).toBe(url);
    expect(prHref(row({ state: "coded", pr_url: null }))).toBeNull();
  });
});

describe("the start checks", () => {
  it("is read again while a check is due, waits or runs", () => {
    for (const state of ["due", "waiting", "running"] as const)
      expect(polls(view([], { starts: [start({ state })] }))).toBe(true);
    for (const state of ["passed", "red", "skipped", "interrupted"] as const)
      expect(polls(view([], { starts: [start({ state })] }))).toBe(false);
  });

  it("is read on until Meridian starts the next wave after a check", () => {
    for (const state of ["passed", "skipped"] as const) {
      const next = { starts: [start({ state })], started_from: 1 };
      expect(polls(view([], next))).toBe(true); // `start` is on, and no run exists yet
      expect(polls(view([], { ...next, paused: true }))).toBe(false);
      expect(polls(view([], { ...next, started_from: null }))).toBe(false);
    }
  });

  it("is not read again in a state that stays: all done, or a wave that something holds", () => {
    for (const [wave, why] of [
      [null, "Each wave is complete"],
      [2, "Make the tickets first: WO-2 has no ticket"],
      [2, "web does not start on main (abc1234)"],
    ] as const)
      expect(
        polls(
          view([], {
            starts: [start({ state: "skipped" })],
            started_from: 1,
            start: { wave, on: false, why },
          }),
        ),
      ).toBe(false);
  });

  it("shows the API's line; while paused, one that has not begun says what it needs", () => {
    const text = "Meridian starts shop on main";
    for (const state of ["due", "waiting"] as const) {
      expect(startText(start({ state, text }), false)).toBe(text);
      expect(startText(start({ state, text }), true)).toBe(
        "Meridian starts shop on main after you press Resume development",
      );
    }
    expect(startText(start({ state: "running", text }), true)).toBe(text);
    expect(startText(start({}), true)).toBe(
      "shop does not start on main (abc1234): exit 1",
    );
  });

  it("says which other repos the next wave still waits for", () => {
    const shop = start({});
    const other = (repo: string, state: Start["state"]) =>
      start({ repo, repo_id: repo, state });
    const line = (...others: Start[]) =>
      skipLine(view([], { starts: [shop, ...others] }), shop);
    const rest = "It starts on a main that does not start.";
    expect(line(other("web", "red"), other("api", "passed"))).toBe(
      `The next wave then waits only for web. ${rest}`,
    );
    expect(line(other("web", "red"), other("api", "due"))).toBe(
      `The next wave then waits only for web and api. ${rest}`,
    );
    expect(
      line(other("web", "red"), other("api", "waiting"), other("b", "running")),
    ).toBe(`The next wave then waits only for web, api and b. ${rest}`);
    expect(line(other("web", "skipped"))).toBe(
      "The next wave starts on a main that does not start.",
    );
  });

  it("says what follows without the check, also after the last wave", () => {
    expect(skipLine(view([]), start({ branch: "main" }))).toBe(
      "The next wave starts on a main that does not start.",
    );
    const last = view([], { start: { wave: null, on: false, why: null } });
    expect(skipLine(last, start({ branch: "trunk" }))).toBe(
      "No wave is left to start. The work ends on a trunk that does not start.",
    );
  });
});
