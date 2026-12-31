import { describe, expect, it } from "vitest";
import {
  answeredNote,
  citedParentDecisions,
  clarificationDecisions,
  coverageGroups,
  type Decision,
  decidedDecisions,
  decisionOrigins,
  examplesNote,
  firstSentence,
  firstToAnswer,
  questionParts,
  type ViewItem,
  waitingLine,
  waitingOnYou,
} from "./whatNeedsYou";

const item = (over: Partial<ViewItem>): ViewItem => ({
  id: "00000000-0000-0000-0000-000000000000",
  kind: "finding",
  state: "open",
  text: "",
  gates: false,
  replies: [],
  reply_authors: [],
  created_at: "2026-11-01T00:00:00Z",
  ...over,
});
const decision = (id: string, rationale: string): Decision => ({
  id,
  blockId: `b-${id}`,
  question: "Q?",
  choice: "C.",
  rationale,
  fromParent: false,
});

// Rationales in the forms of the trial-6 documents (§2).
const ANSWER_ID = "f4ac57f3-1111-4222-8333-444455556666";
const question = item({
  id: ANSWER_ID,
  kind: "question",
  state: "accepted",
  text: "Which import model?",
  replies: [
    "Which import model?",
    "A, with your proposal for retries. More later.",
  ],
  reply_authors: ["agent:claude", "human:owner"],
});
const calls = (reason: string, created_at: string) =>
  item({
    kind: "question",
    item_class: "agent-calls",
    state: "accepted",
    reason,
    created_at,
  });

describe("decisionOrigins", () => {
  it("names who answered a question the rationale cites, with the answer's first sentence", () => {
    const [row] = decisionOrigins(
      [
        decision(
          "DD-PRI-03",
          'f4ac57f3: the owner chose A and replied: "A, with your proposal …"',
        ),
      ],
      [question],
    );
    expect(row.origin).toBe("answer");
    expect(row.originText).toBe("answered by human:owner");
    expect(row.answer).toBe("A, with your proposal for retries.");
  });

  it("an answer wins over the words agent's call: a named call asked again is an answer", () => {
    const [row] = decisionOrigins(
      [
        decision(
          "DD-PRI1-02",
          "f4ac57f3: the owner replied on the agent's call: keep it",
        ),
      ],
      [question, calls("accepted by human:owner", "2026-11-02T00:00:00Z")],
    );
    expect(row.origin).toBe("answer");
  });

  it("an agent's call is kept by the actor of the newest accepted calls list", () => {
    const rows = decisionOrigins(
      [
        decision("DD-PRI1-08", "agent's call, kept by the owner"),
        decision("DD-PRI1-09", "Agent’s call, kept by the owner"),
      ],
      [
        calls("accepted by human:owner", "2026-11-01T00:00:00Z"),
        calls("accepted by human:trial-driver", "2026-11-03T00:00:00Z"),
      ],
    );
    expect(rows.map((r) => [r.origin, r.originText])).toEqual([
      ["agent-call", "agent's call, kept by human:trial-driver"],
      ["agent-call", "agent's call, kept by human:trial-driver"],
    ]);
  });

  it("compares the calls lists by time, not by the text of the timestamp", () => {
    // 01:00+05:00 is 20:00Z on the 2nd: older than 22:00Z, though its text sorts later.
    const [row] = decisionOrigins(
      [decision("DD-PRI1-08", "agent's call, kept by the owner")],
      [
        calls("accepted by human:owner", "2026-11-02T22:00:00Z"),
        calls("accepted by human:trial-driver", "2026-11-03T01:00:00+05:00"),
      ],
    );
    expect(row.originText).toBe("agent's call, kept by human:owner");
  });

  it("a hex token that matches no question is not an answer", () => {
    const [row] = decisionOrigins(
      [decision("DD-PRI-04", "deadbeef: the owner chose B")],
      [question],
    );
    expect(row.origin).toBe("never-asked");
  });

  it("anything else was decided by the design and never asked, and those rows come first", () => {
    const rows = decisionOrigins(
      [
        decision("DD-PRI-01", 'f4ac57f3: the owner replied: "yes"'),
        decision("DD-PRI1-08", "agent's call, kept by the owner"),
        decision(
          "DD-PRI3-18",
          "DD-PRI3-18 sends check names … Fixed for the first release.",
        ),
      ],
      [question],
    );
    expect(rows.map((r) => [r.id, r.originText])).toEqual([
      ["DD-PRI3-18", "decided by the design; never asked"],
      ["DD-PRI1-08", "agent's call"],
      ["DD-PRI-01", "answered by human:owner"],
    ]);
  });
});

describe("waitingOnYou", () => {
  it("lists the open gating items, then the other open questions", () => {
    const rows = waitingOnYou([
      item({ id: "q", kind: "question" }),
      item({ id: "advisory" }),
      item({ id: "blocking", gates: true }),
      item({ id: "closed", gates: true, state: "accepted" }),
    ]);
    expect(rows.map((r) => r.id)).toEqual(["blocking", "q"]);
  });
});

describe("firstSentence", () => {
  it("stops at the first sentence end, on one line", () => {
    expect(firstSentence("One import\nat a time. Then more.")).toBe(
      "One import at a time.",
    );
    expect(firstSentence("v1.2 is kept")).toBe("v1.2 is kept");
  });
});

describe("decisions of a document", () => {
  const sections = [
    {
      id: "design-summary",
      blocks: [
        {
          block_id: "s1",
          label: "",
          fields: {
            summary: "Imports, as DD-PRI-05 says.",
            follows: ["DD-PRI-03"],
          },
        },
      ],
    },
    {
      id: "design-decisions",
      blocks: [
        {
          block_id: "d1",
          label: "DD-PRI1-08",
          fields: {
            question: "Q?",
            state: "decided",
            choice: "One timeout.",
            rationale: "agent's call",
          },
        },
        {
          block_id: "d2",
          label: "DD-PRI1-09",
          fields: { question: "Q2?", state: "pending" },
        },
      ],
    },
  ];

  it("keeps only the decided Design Decisions", () => {
    expect(decidedDecisions(sections).map((d) => d.id)).toEqual(["DD-PRI1-08"]);
  });

  it("takes the parent decisions the child follows or names, with the parent passage's text", () => {
    const passages = [
      {
        block_id: "p3",
        text: "DD-PRI-03 — question: How many imports; at once?; state: decided; alternatives: one; many; choice: One at a time.; rationale: f4ac57f3: the owner chose A",
      },
      {
        block_id: "p5",
        text: "DD-PRI-05 — question: Q5; state: decided; choice: C5; rationale: agent's call",
      },
      {
        block_id: "p6",
        text: "DD-PRI-06 — question: Q6; state: decided; choice: C6",
      },
      { block_id: "p7", text: "DD-PRI-07 — question: Q7; state: pending" },
    ];
    expect(citedParentDecisions(sections, passages)).toEqual([
      {
        id: "DD-PRI-03",
        blockId: "p3",
        question: "How many imports; at once?",
        choice: "One at a time.",
        rationale: "f4ac57f3: the owner chose A",
        fromParent: true,
      },
      {
        id: "DD-PRI-05",
        blockId: "p5",
        question: "Q5",
        choice: "C5",
        rationale: "agent's call",
        fromParent: true,
      },
    ]);
  });
});

describe("waitingLine", () => {
  it("prefers the explanation's plain words, else the note", () => {
    const base = {
      id: "a",
      kind: "finding",
      state: "open",
      text: "[failure] Note one. More.",
      gates: true,
      replies: [],
      reply_authors: [],
      created_at: "2026-11-28T00:00:00Z",
    };
    expect(waitingLine(base)).toBe("[failure] Note one.");
    expect(
      waitingLine({ ...base, explanation: { plain: "Plain one. Two." } }),
    ).toBe("Plain one.");
    expect(waitingLine({ ...base, explanation: null })).toBe(
      "[failure] Note one.",
    );
  });

  it("shows an example as its case and its result", () => {
    const example = {
      requirement: "REQ-LIB-007",
      when: "the reader returns it on Tuesday at 00:01",
      // biome-ignore lint/suspicious/noThenProperty: a part of the example, as the API names it
      then: "the fee is one full day",
    };
    expect(waitingLine(item({ text: "The note.", example }))).toBe(
      "Example: the reader returns it on Tuesday at 00:01 → the fee is one full day",
    );
  });
});

describe("answeredNote", () => {
  // biome-ignore lint/suspicious/noThenProperty: a part of the example, as the API names it
  const example = { requirement: "REQ-LIB-007", when: "w", then: "t" };
  const closed = item({
    id: "a",
    state: "accepted",
    reason: "Confirmed: added as AC-LIB-007.3",
    example,
  });
  it("says what became of the example that the owner answered", () => {
    expect(answeredNote([item({ id: "b" }), closed], "a")).toBe(
      "Example REQ-LIB-007: accepted — Confirmed: added as AC-LIB-007.3",
    );
  });
  it("is null before an answer, and until the page has read the new state", () => {
    expect(answeredNote([closed], null)).toBeNull();
    expect(
      answeredNote([{ ...closed, state: "open", reason: null }], "a"),
    ).toBeNull();
  });
});

describe("examplesNote", () => {
  it("says why the last review made no examples, and what to do", () => {
    expect(examplesNote("TimeoutError: 300 seconds are over.")).toBe(
      "The examples were not made: TimeoutError: 300 seconds are over. Press Review to try again.",
    );
    expect(examplesNote("no output")).toBe(
      "The examples were not made: no output. Press Review to try again.",
    );
  });
  it("is null when they were made", () => {
    expect(examplesNote(null)).toBeNull();
  });
});

// Intent: the decisions of a plan are its clarifications (the owner's answers and the calls
// that the owner kept). "Decisions to check" must show them with their origin, as it shows
// the Design Decisions of a design, so the owner can check what a coding agent will follow.
describe("clarificationDecisions", () => {
  const entry = (label: string, source: string) => ({
    block_id: `b-${label}`,
    label,
    fields: {
      about: "WO-LIB3-01",
      question: `Question of ${label}?`,
      answer: `Answer of ${label}. More words.`,
      source,
    },
  });
  const sections = [
    { id: "work-orders", blocks: [] },
    {
      id: "clarifications",
      blocks: [
        entry("PC-LIB3-01", "owner"),
        entry("PC-LIB3-02", "call"),
        entry("PC-LIB3-03", "fact"),
      ],
    },
  ];

  it("gives one row for each clarification, with the origin from its source", () => {
    const rows = clarificationDecisions(sections);
    expect(
      rows.map((r) => `${r.id}: ${r.origin}, ${r.originText}`).sort(),
    ).toEqual([
      "PC-LIB3-01: answer, answered by the owner",
      "PC-LIB3-02: agent-call, agent's call, kept by the owner",
      "PC-LIB3-03: never-asked, a fact from a source; never asked",
    ]);
    const [first] = rows.filter((r) => r.id === "PC-LIB3-01");
    expect(first).toMatchObject({
      blockId: "b-PC-LIB3-01",
      sectionId: "clarifications",
      question: "Question of PC-LIB3-01?",
      choice: "Answer of PC-LIB3-01. More words.",
      fromParent: false,
      answer: null,
    });
  });

  it("gives no row for a document with no clarifications", () => {
    expect(clarificationDecisions([{ id: "work-orders", blocks: [] }])).toEqual(
      [],
    );
  });
});

// Intent (owner, 2026-12-01, the plan page): the coverage of a plan printed each flow in
// full, 46,000 pixels. A coverage line must be short: the id, the name of the target, and
// what names it. Each list has a count, and the gaps come first.
describe("coverageGroups", () => {
  const coverage = [
    {
      section: "Flows",
      target_id: "LF-LIB3-01",
      target_text:
        "name: Renew a loan; refines: FLOW-LIB-01; steps: step: s1; uses: ['id']",
      claimed_by: ["WO-LIB3-01", "WO-LIB3-02"],
    },
    {
      section: "Flows",
      target_id: "LF-LIB3-02",
      target_text: "name: Return a book; refines: FLOW-LIB-02",
      claimed_by: [],
    },
    {
      section: "Goals",
      target_id: "GOAL-LIB-001",
      target_text:
        "outcome: No member loses a hold without a notice, in each branch of the library and for each kind of loan that the library gives; metric: 0",
      claimed_by: ["FR-LIB-001"],
    },
  ];

  it("gives one group for each section, with a count, the gaps first, and short rows", () => {
    const [flows, goals] = coverageGroups(coverage);
    expect(flows).toMatchObject({ section: "Flows", total: 2, named: 1 });
    expect(flows.rows).toEqual([
      { id: "LF-LIB3-02", name: "Return a book", claimedBy: [] },
      {
        id: "LF-LIB3-01",
        name: "Renew a loan",
        claimedBy: ["WO-LIB3-01", "WO-LIB3-02"],
      },
    ]);
    expect(goals).toMatchObject({ section: "Goals", total: 1, named: 1 });
    // the first field of the target, cut at 100 characters
    expect(goals.rows[0].name).toBe(
      "No member loses a hold without a notice, in each branch of the library and for each kind of loan tha…",
    );
  });
});

// Intent (owner, 2026-12-01): a question of the executor pass is one block of text with a
// tag. The page must show its parts apart: the question, the proposed call, and the home.
describe("questionParts", () => {
  it("splits a question of the executor pass into its parts", () => {
    const text =
      "[plannable] Which level has the log line? A test reads the line. Proposed call: Use info.\n\nHome: design";
    expect(questionParts(text)).toEqual({
      question: "Which level has the log line? A test reads the line.",
      call: "Use info.",
      home: "design",
    });
  });

  it("gives the whole text as the question when it has no such parts", () => {
    expect(questionParts("The loan has no due date.")).toEqual({
      question: "The loan has no due date.",
      call: null,
      home: null,
    });
    expect(questionParts("[plannable] Which port? It matters.")).toEqual({
      question: "Which port? It matters.",
      call: null,
      home: null,
    });
  });
});

// Intent: the first blocking question is open when the page opens, so the owner sees what
// to answer and where; the other lines stay closed, so the document stays near the top.
describe("firstToAnswer", () => {
  it("gives the id of the first blocking question, else null", () => {
    const finding = item({ id: "f", severity: "blocking" });
    const asked = item({ id: "q1", kind: "question", severity: "blocking" });
    const later = item({ id: "q2", kind: "question", severity: "blocking" });
    const advisory = item({ id: "a", kind: "question", severity: "advisory" });
    expect(firstToAnswer([finding, advisory, asked, later])).toBe("q1");
    expect(firstToAnswer([finding, advisory])).toBeNull();
  });
});

// Reviewer finding: the first stored field of a target is not always its name (a contract
// detail starts with a ref). The row must show the name or the title when the target has one.
describe("coverageGroups names", () => {
  it("prefers the name or the title of the target to its first field", () => {
    const [g] = coverageGroups([
      {
        section: "Contracts (detail)",
        target_id: "CD-LIB3-01",
        target_text: "contract: CON-LIB-02; name: Renew operation; detail: D.",
        claimed_by: ["WO-LIB3-01"],
      },
      {
        section: "Contracts (detail)",
        target_id: "CD-LIB3-02",
        target_text: "contract: CON-LIB-03; title: Return operation",
        claimed_by: [],
      },
    ]);
    expect(g.rows.map((r) => r.name)).toEqual([
      "Return operation",
      "Renew operation",
    ]);
  });
});
