import mermaid from "mermaid";
import { describe, expect, it } from "vitest";
import { escapeLabel, flowDiagram } from "./flowDiagram";

// A library loan's `renew` (low-level-flows §3.1): s2 calls the catalog; `on_hold` ends after s2.
const RENEW = {
  name: "renew",
  implements: "CON-LIB-02.renew",
  inputs: ["loan_id"],
  steps: [
    { step: "s1", actor: "LoanService", action: "locks the loan row" },
    {
      step: "s2",
      actor: "LoanService",
      action: "asks for holds",
      calls: "CON-LIB-05.holds_of",
    },
    { step: "s3", actor: "LoanService", action: "moves the due date" },
  ],
  endings: [
    {
      name: "renewed",
      kind: "success",
      after: "s3",
      writes: "the due date",
      releases: ["loan_row_lock"],
      returns: "due_date",
    },
    {
      name: "on_hold",
      kind: "error",
      after: "s2",
      handles: "EH-LIB3-02",
      writes: "nothing",
      returns: "OnHold",
    },
  ],
};

describe("flowDiagram", () => {
  it("draws the caller, each actor and each called contract once", () => {
    const lines = flowDiagram(RENEW).split("\n");
    expect(lines.filter((l) => l.startsWith("participant"))).toEqual([
      "participant p0 as Caller",
      "participant p1 as LoanService",
      "participant p2 as CON-LIB-05",
    ]);
    expect(lines[0]).toBe("sequenceDiagram");
  });

  it("draws one arrow per step with its key, and a break after its `after` step", () => {
    const body = flowDiagram(RENEW).split("\n").slice(4);
    expect(body).toEqual([
      "p0->>p1: CON-LIB-02.renew(loan_id)",
      "p1->>p1: s1 locks the loan row",
      "p1->>p2: s2 CON-LIB-05.holds_of asks for holds",
      "break on_hold (EH-LIB3-02)",
      "  p1-->>p0: OnHold",
      "end",
      "p1->>p1: s3 moves the due date",
      "Note over p1: renewed: writes the due date, releases loan_row_lock",
      "p1-->>p0: due_date",
    ]);
  });

  it("puts an ending after no step at the end, so the diagram still shows it", () => {
    const lost = { ...RENEW, endings: [{ ...RENEW.endings[1], after: "s9" }] };
    expect(flowDiagram(lost).split("\n").slice(-3)).toEqual([
      "break on_hold (EH-LIB3-02)",
      "  p1-->>p0: OnHold",
      "end",
    ]);
  });

  it("escapes model text, so a label cannot end a statement or carry markup", () => {
    expect(escapeLabel("a; b #1 <script>\nend")).toBe(
      "a#59; b #35;1 #lt;script#gt; end",
    );
    const bad = {
      ...RENEW,
      steps: [{ step: "s1", actor: "A;B", action: "x\nend" }],
      endings: [],
    };
    const text = flowDiagram(bad);
    expect(text).toContain("participant p1 as A#59;B");
    expect(text).toContain("p1->>p1: s1 x end");
    expect(text.split("\n")).not.toContain("end");
  });

  it("keeps an actor named Caller apart from the caller", () => {
    const flow = {
      ...RENEW,
      steps: [{ step: "s1", actor: "Caller", action: "rings" }],
      endings: [],
    };
    expect(flowDiagram(flow).split("\n").slice(1, 4)).toEqual([
      "participant p0 as Caller",
      "participant p1 as Caller",
      "p0->>p1: CON-LIB-02.renew(loan_id)",
    ]);
  });

  it("escapes % so a label cannot open a %% directive", () => {
    expect(escapeLabel("%%{init}%%")).toBe("#37;#37;{init}#37;#37;");
  });

  it("draws a malformed record without throwing", () => {
    expect(flowDiagram({ name: "job", steps: "none", endings: null })).toBe(
      [
        "sequenceDiagram",
        "participant p0 as Caller",
        "participant p1 as Flow",
        "p0->>p1: job()",
      ].join("\n"),
    );
  });

  it("gives text that Mermaid parses, with the hostile labels too", async () => {
    const hostile = {
      ...RENEW,
      steps: [
        {
          step: "s1",
          actor: "A;B <x>",
          action: "x # y\nend",
          calls: "CON-LIB-05.x",
        },
      ],
      endings: [{ ...RENEW.endings[1], after: "s1", returns: "a: b; end" }],
    };
    for (const flow of [RENEW, hostile]) {
      expect(await mermaid.parse(flowDiagram(flow))).toMatchObject({
        diagramType: "sequence",
      });
    }
  });
});
