import { describe, expect, it } from "vitest";
import type { components } from "./generated/api";
import { createApi } from "./generated/client";
import {
  appTestsLine,
  baseCheckOutput,
  briefLine,
  changedLine,
  decisionPress,
  earlierTestsLine,
  findingCounts,
  findingSource,
  mergeQuestion,
  pollsWorkOrder,
  press,
  problemLine,
  problemPress,
  proofLineAt,
  readWorkOrder,
  roundsLine,
  ticketErrorLine,
  tierLine,
  walkGroups,
  who,
  whyLine,
  workOrderHref,
} from "./workOrder";

type WorkOrder = components["schemas"]["WorkOrderOut"];

const step = (path: string, group: string) => ({
  path,
  group,
  sentence: "",
  added: 1,
  removed: 0,
  href: null,
});

function wo(over: Partial<WorkOrder> = {}): WorkOrder {
  return {
    state: "pr_open",
    head_sha: "9c2e41b0000",
    tier_start: "small",
    tier_now: "standard",
    model_start: "haiku",
    model_now: "sonnet",
    rounds_pre: 2,
    rounds_post: 5,
    cap: 5,
    brief: null,
    brief_due: false,
    brief_failed: null,
    findings: [],
    ...over,
  } as WorkOrder;
}

const brief = (sha: string) =>
  ({
    sha,
    overview: "",
    tests: "",
    security: "",
    effort: 2,
    effort_why: "",
    walk: [],
  }) as WorkOrder["brief"];

describe("who", () => {
  it("names the owner, not the actor id", () => {
    expect(who("human:ianynchen")).toBe("Owner");
    expect(who("owner")).toBe("Owner");
    expect(who("meridian")).toBe("Meridian");
    expect(who("agent:opus")).toBe("agent:opus");
  });
});

const event = (kind: string, detail: Record<string, unknown>) =>
  ({
    at: "2026-12-16T10:00:00Z",
    actor: "meridian",
    kind,
    sha: null,
    detail,
  }) as WorkOrder["events"][number];

describe("appTestsLine", () => {
  const line = (over: Record<string, unknown>) =>
    appTestsLine(
      event("app_tests", {
        platform: "ios",
        ran: 12,
        exit: 0,
        seconds: 34.2,
        ...over,
      }),
    );

  it("says what ran outside the sandbox and its result", () => {
    expect(line({})).toBe(
      "App tests ran outside the sandbox: iPhone, 12 tests, passed, 34 s",
    );
    expect(line({ platform: "mac", ran: 1, exit: 65 })).toBe(
      "App tests ran outside the sandbox: Mac, 1 test, failed, 34 s",
    );
  });
  it("says that Meridian stopped them", () => {
    expect(line({ ran: 0, exit: -9 })).toBe(
      "App tests ran outside the sandbox: iPhone, 0 tests, stopped, 34 s",
    );
  });
  it("is null for another event", () => {
    expect(appTestsLine(event("gate", {}))).toBeNull();
  });
});

describe("earlierTestsLine", () => {
  const line = (...results: string[]) =>
    earlierTestsLine(
      event("earlier_tests", {
        results: results.map((result) => ({ result })),
      }),
    );

  it("counts each result that is there", () => {
    expect(line("held", "other_rule", "held")).toBe(
      "Earlier tests: 3 checked, 2 held, 1 other rule",
    );
    expect(line("no_test", "proves", "fails")).toBe(
      "Earlier tests: 3 checked, 1 failed, 1 still proven, 1 with no test",
    );
  });
  it("says that a later change leaves none to check", () => {
    expect(line()).toBe("Earlier tests: none to check now");
  });
  it("is null for another event", () => {
    expect(earlierTestsLine(event("gate", {}))).toBeNull();
  });
});

describe("problemLine", () => {
  const problems = [
    { id: "p1", path: "billing/invoice.py", line: 88 },
    { id: "p2", path: null, line: null },
  ] as WorkOrder["problems"];

  it("says what the press on a problem did, and where the problem is", () => {
    const made = { finding: "p1", number: "#214", url: "https://x/214" };
    expect(problemLine(event("problem_ticket", made), problems)).toBe(
      "Ticket #214 for the problem at billing/invoice.py:88",
    );
    const failed = { finding: "p1", error: "GitHub answered 502" };
    expect(problemLine(event("problem_ticket", failed), problems)).toBe(
      "No ticket for the problem at billing/invoice.py:88: GitHub answered 502",
    );
    expect(
      problemLine(event("problem_drop", { finding: "p1" }), problems),
    ).toBe("Dropped the problem at billing/invoice.py:88");
  });
  it("names no place for a problem with no file or not on the page", () => {
    for (const finding of ["p2", "p9"])
      expect(problemLine(event("problem_drop", { finding }), problems)).toBe(
        "Dropped a problem outside this task",
      );
  });
  it("is null for another event", () => {
    expect(problemLine(event("gate", {}), problems)).toBeNull();
  });
});

describe("findingSource", () => {
  it("names the test of an earlier scenario, and keeps each other source", () => {
    expect(findingSource("earlier-test")).toBe("Test of an earlier scenario");
    expect(findingSource("gate:red-proof")).toBe("gate:red-proof");
  });
});

describe("baseCheckOutput", () => {
  const red = event("failed", {
    reason: "The check command is red",
    base_check: "failed",
    output: "FAIL: test_total",
  });

  it("gives the output of the red check", () => {
    const events = [red, event("started", {})];
    expect(baseCheckOutput(wo({ state: "failed", events }))).toBe(
      "FAIL: test_total",
    );
  });
  it("is null when a newer failure has another cause", () => {
    const events = [event("failed", { reason: "down" }), red];
    expect(baseCheckOutput(wo({ state: "failed", events }))).toBeNull();
  });
  it("is null when the run is not failed", () => {
    const events = [event("again", {}), red];
    expect(baseCheckOutput(wo({ state: "coding", events }))).toBeNull();
  });
  it("is null when the output is blank", () => {
    for (const output of ["", " \n"]) {
      const events = [event("failed", { base_check: "failed", output })];
      expect(baseCheckOutput(wo({ state: "failed", events }))).toBeNull();
    }
  });
});

describe("pollsWorkOrder", () => {
  it("polls each state but merged and closed, and not with no run", () => {
    const states = [
      "waiting",
      "coding",
      "coded",
      "review",
      "fixing",
      "gate",
      "pr_open",
      "pr_review",
      "pr_brief",
      "pr_decisions",
      "stopped",
      "failed",
      "interrupted",
    ] as const;
    for (const state of states)
      expect(pollsWorkOrder(wo({ state }))).toBe(true);
    expect(pollsWorkOrder(wo({ state: "merged" }))).toBe(false);
    expect(pollsWorkOrder(wo({ state: "closed" }))).toBe(false);
    expect(pollsWorkOrder(null)).toBe(false);
  });
});

describe("mergeQuestion", () => {
  const found = (severity: "important" | "nit", open: boolean) =>
    ({ severity, open }) as WorkOrder["findings"][number];
  const reason = (kind: string, text: string) => ({ kind, text });
  const issues = (over: Partial<WorkOrder>) =>
    wo({
      verdict: "has_issues",
      pr_number: 57,
      ticket_number: "#42",
      findings: [found("important", true), found("important", true)],
      verdict_reasons: [
        reason("findings", "2 Important findings are not closed"),
      ],
      ...over,
    });

  it("asks nothing for a PR that passes", () => {
    expect(mergeQuestion(wo({ verdict: "passes" }))).toBeNull();
  });
  it("counts the open Important findings when they are the only reason", () => {
    expect(
      mergeQuestion(
        issues({
          findings: [
            found("important", true),
            found("important", true),
            found("important", false),
            found("nit", true),
          ],
        }),
      ),
    ).toEqual({
      title: "Merge with 2 open Important findings?",
      reasons: ["2 Important findings are not closed"],
      body: "Meridian records this as overruled by you, then merges head 9c2e41b of PR #57 with a squash and closes ticket #42. The next wave starts when the work orders that agents build in this wave are complete.",
    });
    expect(
      mergeQuestion(issues({ findings: [found("important", true)] }))?.title,
    ).toBe("Merge with 1 open Important finding?");
  });
  it("names no count with a tests or a review reason", () => {
    for (const r of [
      reason("tests", "The scenario S1 has no test in the run report"),
      reason("review", "The PR review failed: the model timed out"),
    ]) {
      const asked = mergeQuestion(
        issues({
          verdict_reasons: [
            r,
            reason("findings", "2 Important findings are not closed"),
          ],
        }),
      );
      expect(asked?.title).toBe("Merge with these issues?");
      expect(asked?.reasons).toEqual([
        r.text,
        "2 Important findings are not closed",
      ]);
    }
  });
  it("leaves the ticket out when there is none, and gives its number as it is", () => {
    expect(mergeQuestion(issues({ ticket_number: null }))?.body).toBe(
      "Meridian records this as overruled by you, then merges head 9c2e41b of PR #57 with a squash. The next wave starts when the work orders that agents build in this wave are complete.",
    );
    expect(mergeQuestion(issues({ ticket_number: "BILL-7" }))?.body).toContain(
      "with a squash and closes ticket BILL-7. The next",
    );
  });
});

describe("ticketErrorLine", () => {
  it("says what the owner does by hand", () => {
    const error = "GitHub refused the token (401)";
    expect(ticketErrorLine(wo({ state: "merged", ticket_error: error }))).toBe(
      "The ticket was not closed: GitHub refused the token (401). Close it by hand.",
    );
    expect(ticketErrorLine(wo({ state: "closed", ticket_error: error }))).toBe(
      "The ticket did not get the comment: GitHub refused the token (401). Close the ticket when the work is merged in another PR.",
    );
    // a message of GitHub can end with a full stop
    expect(
      ticketErrorLine(wo({ state: "merged", ticket_error: "Not allowed." })),
    ).toBe("The ticket was not closed: Not allowed. Close it by hand.");
    expect(
      ticketErrorLine(wo({ state: "merged", ticket_error: null })),
    ).toBeNull();
  });
});

describe("whyLine", () => {
  const tag = (why: string) => ({ kind: "work" as const, text: "fixing", why });
  const why = "corrects the code · round 1 of 5";
  it("says what goes on in an integration run", () => {
    for (const state of ["coding", "review", "fixing"] as const)
      expect(whyLine(wo({ state, breaks: [], tag: tag(why) }))).toBe(why);
  });
  it("says why a run failed", () => {
    const failed = { state: "failed", tag: tag("No report.") } as const;
    expect(whyLine(wo({ ...failed, breaks: null }))).toBe("No report.");
  });
  it("is null when the page says it in another place", () => {
    expect(
      whyLine(wo({ state: "fixing", breaks: null, tag: tag("round 1 of 5") })),
    ).toBeNull();
    expect(
      whyLine(wo({ state: "pr_open", breaks: [], tag: tag("CI is running") })),
    ).toBeNull();
  });
});

describe("changedLine", () => {
  it("names the plan revision that changed the work order", () => {
    expect(changedLine(wo({ changed: 4 }))).toBe(
      "The work order changed (plan revision 4).",
    );
    expect(changedLine(wo({ changed: null }))).toBeNull();
  });
});

describe("press", () => {
  it("a refused note keeps its text", async () => {
    const refused = async () => ({
      error: { detail: "The work order left the plan." },
    });
    expect(await press(refused, "Use a set.")).toEqual({
      text: "Use a set.",
      error: "The work order left the plan.",
      view: null,
    });
    const down = async () => {
      throw new TypeError("Failed to fetch");
    };
    expect(await press(down, "Use a set.")).toEqual({
      text: "Use a set.",
      error: "TypeError: Failed to fetch",
      view: null,
    });
  });
  it("a success clears the text and gives the new view", async () => {
    const view = wo({ verdict: "has_issues" });
    expect(await press(async () => ({ data: view }), "Use a set.")).toEqual({
      text: "",
      error: "",
      view,
    });
  });
});

describe("briefLine", () => {
  it("says why there is no brief", () => {
    expect(briefLine(wo())).toEqual([
      "The review brief is written when the PR waits on you.",
    ]);
    expect(briefLine(wo({ brief_due: true }))).toEqual([
      "The review brief waits for a slot.",
    ]);
    expect(briefLine(wo({ brief_failed: "the model timed out" }))).toEqual([
      "The review brief failed: the model timed out",
    ]);
  });
  it("names an older head, and is silent for the current brief", () => {
    expect(briefLine(wo({ brief: brief("4f10a2e1234") }))).toEqual([
      "for 4f10a2e, the head is now 9c2e41b",
    ]);
    expect(briefLine(wo({ brief: brief("9c2e41b0000") }))).toEqual([]);
  });
  it("shows the failure and the older head together", () => {
    expect(
      briefLine(wo({ brief: brief("4f10a2e1234"), brief_failed: "timed out" })),
    ).toEqual([
      "The review brief failed: timed out",
      "for 4f10a2e, the head is now 9c2e41b",
    ]);
  });
  it("says Meridian is writing the brief during pr_brief", () => {
    expect(briefLine(wo({ state: "pr_brief" }))).toEqual([
      "Meridian is writing the review brief.",
    ]);
    expect(
      briefLine(wo({ state: "pr_brief", brief: brief("4f10a2e1234") })),
    ).toEqual([
      "for 4f10a2e, the head is now 9c2e41b",
      "Meridian is writing the review brief.",
    ]);
  });
});

describe("proofLineAt", () => {
  const output = "run 1: exit 0\n  refund \t 10000\nrefund 100\n";
  it("finds the line when only its spaces are different", () => {
    expect(proofLineAt(output, "refund 10000 ")).toBe(1);
  });
  it("is -1 when the output has no such line", () => {
    expect(proofLineAt(output, "refund 1000")).toBe(-1);
  });
});

describe("tierLine", () => {
  it("shows both tiers with their models, or one", () => {
    expect(tierLine(wo())).toBe("small → standard (haiku, then sonnet)");
    expect(tierLine(wo({ tier_start: "standard" }))).toBe("standard (sonnet)");
    expect(tierLine(wo({ model_start: null, model_now: null }))).toBe(
      "small → standard",
    );
    expect(tierLine(wo({ tier_start: "standard", model_now: null }))).toBe(
      "standard",
    );
  });
});

describe("roundsLine", () => {
  it("shows the rounds before and after the PR", () => {
    expect(roundsLine(wo())).toBe("before the PR 2 of 5 · after it 5 of 5");
  });
});

describe("findingCounts", () => {
  it("counts open and closed", () => {
    const f = (open: boolean) => ({ open }) as WorkOrder["findings"][number];
    expect(
      findingCounts(wo({ findings: [f(true), f(false), f(false)] })),
    ).toEqual({ open: 1, closed: 2 });
  });
});

describe("walkGroups", () => {
  it("joins consecutive steps of a group and numbers on", () => {
    const v = wo({
      brief: {
        ...brief("9c2e41b0000"),
        walk: [
          step("a", "G1"),
          step("b", "G1"),
          step("c", "G2"),
          step("d", "G1"),
        ],
      },
    } as Partial<WorkOrder>);
    expect(
      walkGroups(v).map((g) => [g.group, g.steps.map((s) => s.path)]),
    ).toEqual([
      ["G1", ["a", "b"]],
      ["G2", ["c"]],
      ["G1", ["d"]],
    ]);
    expect(walkGroups(wo())).toEqual([]);
  });
});

describe("workOrderHref", () => {
  it("links the page with the TDD id", () => {
    expect(workOrderHref("p1", "t1", "WO-ORD-01")).toBe(
      "/projects/p1/plans/work/WO-ORD-01?tdd=t1",
    );
  });
});

describe("readWorkOrder", () => {
  const view = wo();
  const io = (
    reads: Record<
      string,
      { data?: WorkOrder; status: number; message?: string }
    >,
    tdds: string[] | Error = [],
  ) => ({
    listTdds: async () => {
      if (tdds instanceof Error) throw tdds;
      return tdds;
    },
    read: async (t: string) => reads[t] ?? { status: 404 },
  });

  it("reads the TDD of the link", async () => {
    expect(
      await readWorkOrder("t1", io({ t1: { data: view, status: 200 } })),
    ).toEqual({
      kind: "found",
      view,
      tddId: "t1",
    });
  });
  it("a 404 for the TDD of the link is missing", async () => {
    expect(await readWorkOrder("t1", io({}, ["t2"]))).toEqual({
      kind: "missing",
    });
  });
  it("with no link, tries each TDD until one has the work order", async () => {
    expect(
      await readWorkOrder(
        null,
        io({ t2: { data: view, status: 200 } }, ["t1", "t2"]),
      ),
    ).toEqual({ kind: "found", view, tddId: "t2" });
    expect(await readWorkOrder(null, io({}, ["t1", "t2"]))).toEqual({
      kind: "missing",
    });
  });
  it("a failed TDD list is an error, not missing", async () => {
    expect(await readWorkOrder(null, io({}, new Error("down")))).toEqual({
      kind: "error",
      message: "Error: down",
    });
  });
  it("a non-404 failure keeps its message and stops", async () => {
    expect(
      await readWorkOrder(
        null,
        io(
          {
            t1: { status: 500, message: "store is down" },
            t2: { data: view, status: 200 },
          },
          ["t1", "t2"],
        ),
      ),
    ).toEqual({ kind: "error", message: "store is down" });
  });
});

describe("decisionPress", () => {
  const url = "/documents/t1/development/work/WO-1/decisions";
  const answer = (status: number, body: unknown) => {
    const sent: { path: string; body: string }[] = [];
    const api = createApi(async (input) => {
      const r = input as Request;
      sent.push({ path: new URL(r.url).pathname, body: await r.text() });
      return Response.json(body, { status });
    });
    return { api, sent };
  };

  it("calls the route of each act", async () => {
    const { api, sent } = answer(200, wo());
    await decisionPress(api, "t1", "WO-1", { act: "check" });
    await decisionPress(api, "t1", "WO-1", { act: "send_back", finding: "f1" });
    await decisionPress(api, "t1", "WO-1", {
      act: "defer",
      finding: "f1",
      reason: "At start.",
    });
    expect(sent).toEqual([
      { path: `${url}/check`, body: "" },
      { path: `${url}/f1/send-back`, body: "" },
      { path: `${url}/f1/defer`, body: '{"reason":"At start."}' },
    ]);
  });
  it("keeps the reason when the act is refused", async () => {
    const { api } = answer(409, { detail: "The finding is settled." });
    const reason = "At start.";
    expect(
      await press(
        () =>
          decisionPress(api, "t1", "WO-1", {
            act: "defer",
            finding: "f1",
            reason,
          }),
        reason,
      ),
    ).toEqual({ text: reason, error: "The finding is settled.", view: null });
  });
});

describe("problemPress", () => {
  it("calls the route of each press", async () => {
    const sent: string[] = [];
    const api = createApi(async (input) => {
      const r = input as Request;
      sent.push(`${r.method} ${new URL(r.url).pathname}`);
      return Response.json(wo());
    });
    for (const act of ["ticket", "drop"] as const)
      await problemPress(api, "t1", "WO-1", act, "p1");
    const url = "/documents/t1/development/work/WO-1/problems/p1";
    expect(sent).toEqual([`POST ${url}/ticket`, `POST ${url}/drop`]);
  });
});
