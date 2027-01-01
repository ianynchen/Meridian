import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { WorkOrder } from "@/lib/workOrder";
import { ProblemRow, Problems } from "./Problems";

type Problem = WorkOrder["problems"][number];

const problem: Problem = {
  id: "p1",
  path: "billing/invoice.py",
  line: 88,
  scenario: "Tax is rounded before the sum.",
  why: "The total can be wrong by some cents.",
  sources: ["coder"],
  state: "open",
  ticket_number: null,
  ticket_url: null,
  error: null,
  proof: null,
  proof_refused: null,
};
const ticket: Partial<Problem> = {
  id: "p2",
  state: "ticket",
  ticket_number: "#214",
  ticket_url: "https://github.com/a/billing/issues/214",
};
const dropped: Partial<Problem> = { id: "p3", state: "dropped" };

const html = (
  problems: Partial<Problem>[],
  ticket_off: string | null = null,
  locked = false,
) =>
  renderToStaticMarkup(
    createElement(Problems, {
      v: {
        work_order: "WO-1",
        problems: problems.map((p) => ({ ...problem, ...p })),
        ticket_off,
      } as WorkOrder,
      tddId: "t1",
      onView: () => {},
      reread: async () => {},
      locked,
      onBusy: () => {},
    }),
  );
const buttons = (out: string, name: string) =>
  out.match(new RegExp(`<button[^>]*>${name}`, "g")) ?? [];

describe("Problems", () => {
  it("is not there with no problem", () => {
    expect(html([])).toBe("");
  });
  it("counts the problems with no decision in the title", () => {
    expect(html([{}, { id: "p4" }, ticket, dropped])).toContain(
      "Problems outside this task (2)</h2>",
    );
    expect(html([ticket])).toContain("Problems outside this task (0)</h2>");
  });
  it("shows the place, the problem, the effect and who saw it", () => {
    const out = html([{}]);
    for (const text of [
      ">billing/invoice.py:88</p>",
      "Tax is rounded before the sum.",
      "The total can be wrong by some cents.",
      "Seen by the coding agent",
    ])
      expect(out).toContain(text);
    expect(buttons(out, "Make ticket")).toHaveLength(1);
    expect(buttons(out, "Drop")).toHaveLength(1);
    expect(out).not.toContain("disabled");
    expect(out).not.toContain("<details");
  });
  it("starts with the text when there is no file, and has no empty effect", () => {
    const out = html([
      { path: null, line: null, scenario: "lodash has an advisory.", why: "" },
    ]);
    expect(out).toMatch(/<li[^>]*><p>lodash has an advisory\.<\/p><p class="s/);
    expect(out).not.toContain("null");
  });
  it("names each source one time", () => {
    const seen = (...sources: string[]) =>
      html([{ sources }]).match(/Seen by [^<]+\b/)?.[0];
    expect(seen("reviewer:security")).toBe("Seen by the reviewer");
    expect(seen("gate:semgrep")).toBe("Seen by the checks");
    expect(seen("coder", "reviewer:a", "reviewer:b")).toBe(
      "Seen by the coding agent and the reviewer",
    );
  });
  it("shows a ticket as a link, with no button", () => {
    const out = html([ticket]);
    expect(out).toMatch(
      /<a href="https:\/\/github\.com\/a\/billing\/issues\/214"[^>]*>#214<\/a>/,
    );
    expect(out).not.toContain("<button");
  });
  it("keeps the dropped ones in a closed fold, with only Make ticket", () => {
    const out = html([ticket, dropped]);
    const fold = out.slice(out.indexOf("<details>"));
    expect(fold).toContain("<summary>Dropped (1)</summary>");
    expect(fold).toContain("Tax is rounded before the sum.");
    expect(buttons(fold, "Make ticket")).toHaveLength(1);
    expect(buttons(out, "Drop")).toHaveLength(0);
  });
  it("turns Make ticket off with no target; the reason is below the list", () => {
    const out = html([{}, dropped], "no issues link for billing");
    const id = out.match(/id="([^"]+)">[^<]*no issues link for billing/)?.[1];
    expect(id).toBeTruthy();
    expect(buttons(out, "Make ticket")).toHaveLength(2);
    for (const b of buttons(out, "Make ticket")) {
      expect(b).toContain('disabled=""');
      expect(b).toContain(`aria-describedby="${id}"`);
    }
    expect(buttons(out, "Drop")[0]).not.toContain("disabled");
    expect(out.indexOf("no issues link")).toBeGreaterThan(
      out.lastIndexOf("</li>"),
    );
  });
  it("gives no reason when no button is there", () => {
    expect(html([ticket], "no issues link for billing")).not.toContain(
      "no issues link",
    );
  });
  it("shows the error of a failed press in its row; the buttons stay on", () => {
    const out = html([{ error: "GitHub answered 502" }, { id: "p4" }]);
    const [first, second] = out.split("</li>");
    expect(first).toContain('<p role="alert">GitHub answered 502</p>');
    expect(second).not.toContain("alert");
    expect(out).not.toContain("disabled");
  });
  it("shows no old error in a row with its ticket", () => {
    expect(html([{ ...ticket, error: "Failed to fetch" }])).not.toContain(
      "alert",
    );
  });
  it("is off while another panel of the page is open", () => {
    const out = html([{}], null, true);
    expect(buttons(out, "Make ticket")[0]).toContain('disabled=""');
    expect(buttons(out, "Drop")[0]).toContain('disabled=""');
  });
  it("keeps the proof of a run", () => {
    const out = html([
      {
        proof: {
          command: "pytest -q",
          files: [],
          line: "1 failed",
          expected: "1 passed",
          exit: 1,
          output: "1 failed",
        },
      },
      { id: "p4", proof_refused: "The command did not run." },
    ]);
    expect(out).toContain("Proven by a run");
    expect(out).toContain("pytest -q");
    expect(out).toContain("Proof refused: The command did not run.");
  });
});

describe("ProblemRow", () => {
  const row = (going: "ticket" | "drop" | null) =>
    renderToStaticMarkup(
      createElement(ProblemRow, {
        p: { ...problem, error: "GitHub answered 502" },
        offId: undefined,
        off: going !== null,
        going,
        error: "GitHub answered 502",
        onPress: () => {},
      }),
    );
  it("turns both buttons off while a press goes, and hides the old error", () => {
    for (const [going, name] of [
      ["ticket", "Making the ticket…"],
      ["drop", "Dropping…"],
    ] as const) {
      const out = row(going);
      expect(out.match(/<button[^>]*disabled=""/g)).toHaveLength(2);
      expect(out).toContain(name);
      expect(out).not.toContain("alert");
    }
  });
});
