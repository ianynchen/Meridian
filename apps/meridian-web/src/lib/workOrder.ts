import type { components } from "./generated/api";
import { type createApi, errorDetail } from "./generated/client";

export type WorkOrder = components["schemas"]["WorkOrderOut"];
type WalkLink = components["schemas"]["WalkLinkOut"];

const sha7 = (s: string | null) => (s ?? "").slice(0, 7);

const WHO: Record<string, string> = {
  reviewer: "Reviewer",
  agent: "Agent",
  meridian: "Meridian",
  owner: "Owner",
};
/** The name of an event's actor; the owner's id is `human:<id>`. */
export const who = (actor: string) =>
  actor.startsWith("human:") ? "Owner" : (WHO[actor] ?? actor);

/** The page reads again until the run ends: a note, a verdict or a merge on GitHub changes it in
 * the background. */
export function pollsWorkOrder(v: WorkOrder | null): boolean {
  return !!v && v.state !== "merged" && v.state !== "closed";
}

/** What the check command printed on the base branch before the coding, when that stopped the run.
 * The events are newest first. */
export function baseCheckOutput(v: WorkOrder): string | null {
  if (v.state !== "failed") return null;
  const detail = v.events.find((e) => e.kind === "failed")?.detail;
  if (detail?.base_check !== "failed") return null;
  const { output } = detail;
  return typeof output === "string" && output.trim() ? output : null;
}

/** One start of app tests outside the sandbox, as the audit trail says it; null for another event. */
export function appTestsLine(e: WorkOrder["events"][number]): string | null {
  if (e.kind !== "app_tests") return null;
  const { platform, ran, exit, seconds } = e.detail;
  // Meridian writes a negative exit code when it stopped the tests
  const result =
    exit === 0 ? "passed" : Number(exit) < 0 ? "stopped" : "failed";
  return `App tests ran outside the sandbox: ${platform === "ios" ? "iPhone" : "Mac"}, ${ran} ${ran === 1 ? "test" : "tests"}, ${result}, ${Math.round(Number(seconds))} s`;
}

const EARLIER: [string, string][] = [
  ["held", "held"],
  ["fails", "failed"],
  ["proves", "still proven"],
  ["other_rule", "other rule"],
  ["no_test", "with no test"],
];
/** One check of the tests of earlier scenarios, by result; null for another event. */
export function earlierTestsLine(
  e: WorkOrder["events"][number],
): string | null {
  if (e.kind !== "earlier_tests") return null;
  const results = e.detail.results as { result: string }[];
  // the run took its earlier edits back, or the text is not in force any more
  if (results.length === 0) return "Earlier tests: none to check now";
  const counts = EARLIER.map(([result, words]) => {
    const n = results.filter((r) => r.result === result).length;
    return n > 0 ? `, ${n} ${words}` : "";
  });
  return `Earlier tests: ${results.length} checked${counts.join("")}`;
}

/** The file and the line of a problem outside the task; null for one with no file. */
export const problemPlace = (p: { path: string | null; line: number | null }) =>
  p.path && `${p.path}${p.line === null ? "" : `:${p.line}`}`;

/** One press on a problem outside the task, as the audit trail says it; null for another event. */
export function problemLine(
  e: WorkOrder["events"][number],
  problems: WorkOrder["problems"],
): string | null {
  if (e.kind !== "problem_ticket" && e.kind !== "problem_drop") return null;
  const { finding, number, error } = e.detail;
  const pressed = problems.find((p) => p.id === finding);
  const place = pressed && problemPlace(pressed);
  const name = place
    ? `the problem at ${place}`
    : "a problem outside this task";
  if (e.kind === "problem_drop") return `Dropped ${name}`;
  return error
    ? `No ticket for ${name}: ${error}`
    : `Ticket ${number} for ${name}`;
}

/** Where a finding comes from: the API's word, or plain words for it. */
export const findingSource = (source: string) =>
  source === "earlier-test" ? "Test of an earlier scenario" : source;

/** The question before a merge with open issues; null when one press merges. */
export function mergeQuestion(
  v: WorkOrder,
): { title: string; reasons: string[]; body: string } | null {
  if (v.verdict !== "has_issues") return null;
  const n = v.findings.filter(
    (f) => f.open && f.severity === "important",
  ).length;
  const onlyFindings = v.verdict_reasons.every((r) => r.kind === "findings");
  const ticket = v.ticket_number ? ` and closes ticket ${v.ticket_number}` : "";
  return {
    title: onlyFindings
      ? `Merge with ${n} open Important ${n === 1 ? "finding" : "findings"}?`
      : "Merge with these issues?",
    reasons: v.verdict_reasons.map((r) => r.text ?? "").filter(Boolean),
    body: `Meridian records this as overruled by you, then merges head ${sha7(v.head_sha)} of PR #${v.pr_number} with a squash${ticket}. The next wave starts when the work orders that agents build in this wave are complete.`,
  };
}

/** What the owner does by hand when the end of the run could not update the ticket. */
export function ticketErrorLine(v: WorkOrder): string | null {
  if (v.ticket_error === null) return null;
  const error = v.ticket_error.replace(/\.$/, "");
  return v.state === "merged"
    ? `The ticket was not closed: ${error}. Close it by hand.`
    : `The ticket did not get the comment: ${error}. Close the ticket when the work is merged in another PR.`;
}

/** The line under the title: why the run failed, or which agent or step of an integration run works.
 * The page shows the line of each other run in its facts or its reasons. */
export function whyLine(v: WorkOrder): string | null {
  const works =
    v.breaks !== null && ["coding", "review", "fixing"].includes(v.state);
  return v.state === "failed" || works ? v.tag.why : null;
}

export function changedLine(v: WorkOrder): string | null {
  return v.changed === null
    ? null
    : `The work order changed (plan revision ${v.changed}).`;
}

/** One press and what its form shows next: the new view and an empty box, or the refusal and the
 * text that the owner typed. */
export async function press(
  call: () => Promise<{ data?: WorkOrder; error?: unknown }>,
  text: string,
): Promise<{ text: string; error: string; view: WorkOrder | null }> {
  try {
    const { data, error } = await call();
    if (data) return { text: "", error: "", view: data };
    return { text, error: errorDetail(error), view: null };
  } catch (e) {
    return { text, error: String(e), view: null };
  }
}

/** What a person does in the section "Decisions". */
export type DecisionPress =
  | { act: "check" }
  | { act: "send_back"; finding: string }
  | { act: "defer"; finding: string; reason: string };

/** The request of one act on the decisions. */
export function decisionPress(
  api: ReturnType<typeof createApi>,
  tddId: string,
  workOrder: string,
  p: DecisionPress,
): Promise<{ data?: WorkOrder; error?: unknown }> {
  const path = { document_id: tddId, work_order: workOrder };
  if (p.act === "check")
    return api.POST(
      "/documents/{document_id}/development/work/{work_order}/decisions/check",
      { params: { path } },
    );
  const params = { path: { ...path, finding_id: p.finding } };
  return p.act === "send_back"
    ? api.POST(
        "/documents/{document_id}/development/work/{work_order}/decisions/{finding_id}/send-back",
        { params },
      )
    : api.POST(
        "/documents/{document_id}/development/work/{work_order}/decisions/{finding_id}/defer",
        { params, body: { reason: p.reason } },
      );
}

/** What the owner does with a problem outside the task. */
export type ProblemAct = "ticket" | "drop";

/** The request of one press on a problem outside the task. */
export function problemPress(
  api: ReturnType<typeof createApi>,
  tddId: string,
  workOrder: string,
  act: ProblemAct,
  problem: string,
): Promise<{ data?: WorkOrder; error?: unknown }> {
  const params = {
    path: { document_id: tddId, work_order: workOrder, finding_id: problem },
  };
  return act === "ticket"
    ? api.POST(
        "/documents/{document_id}/development/work/{work_order}/problems/{finding_id}/ticket",
        { params },
      )
    : api.POST(
        "/documents/{document_id}/development/work/{work_order}/problems/{finding_id}/drop",
        { params },
      );
}

/** The lines the Review brief section says besides the brief: why there is none, that a try
 * failed, that the brief is for an older head. Empty: the brief is for the head. */
export function briefLine(v: WorkOrder): string[] {
  const failed =
    v.brief_failed !== null
      ? [`The review brief failed: ${v.brief_failed}`]
      : [];
  const writing =
    v.state === "pr_brief" ? ["Meridian is writing the review brief."] : [];
  if (v.brief === null) {
    if (failed.length || writing.length) return [...failed, ...writing];
    return [
      v.brief_due
        ? "The review brief waits for a slot."
        : "The review brief is written when the PR waits on you.",
    ];
  }
  const older =
    v.brief.sha === v.head_sha
      ? []
      : [`for ${sha7(v.brief.sha)}, the head is now ${sha7(v.head_sha)}`];
  return [...failed, ...older, ...writing];
}

/** The index of the proof line in the lines of the output, -1 when it is not there. Only the words
 * count, as in the check of the API. */
export function proofLineAt(output: string, line: string): number {
  const words = (s: string) => s.trim().split(/\s+/).join(" ");
  return output.split("\n").findIndex((l) => words(l) === words(line));
}

/** "small → standard (haiku, then sonnet)"; one tier: "standard (sonnet)". */
export function tierLine(v: WorkOrder): string {
  const models = (names: (string | null)[]) => {
    const [a, b] = names;
    return a && b ? ` (${a}, then ${b})` : "";
  };
  if (v.tier_start === v.tier_now)
    return `${v.tier_now}${v.model_now ? ` (${v.model_now})` : ""}`;
  return `${v.tier_start} → ${v.tier_now}${models([v.model_start, v.model_now])}`;
}

export function roundsLine(v: WorkOrder): string {
  return `before the PR ${v.rounds_pre} of ${v.cap} · after it ${v.rounds_post} of ${v.cap}`;
}

export function findingCounts(v: WorkOrder): { open: number; closed: number } {
  const open = v.findings.filter((f) => f.open).length;
  return { open, closed: v.findings.length - open };
}

/** The walk by group (consecutive steps of one group together, in the model's order). */
export function walkGroups(
  v: WorkOrder,
): { group: string; steps: WalkLink[] }[] {
  const groups: { group: string; steps: WalkLink[] }[] = [];
  for (const s of v.brief?.walk ?? []) {
    const last = groups[groups.length - 1];
    if (last?.group === s.group) last.steps.push(s);
    else groups.push({ group: s.group, steps: [s] });
  }
  return groups;
}

export function workOrderHref(
  projectId: string,
  tddId: string,
  workOrder: string,
): string {
  return `/projects/${projectId}/plans/work/${encodeURIComponent(workOrder)}?tdd=${tddId}`;
}

export type ReadResult =
  | { kind: "found"; view: WorkOrder; tddId: string }
  | { kind: "missing" }
  | { kind: "error"; message: string };

/** One read of the page: the TDD of the link, or each TDD of the project in turn. A 404 moves on
 * to the next TDD; any other failure is an error, not "no run". */
export async function readWorkOrder(
  tddId: string | null,
  io: {
    listTdds: () => Promise<string[]>;
    read: (
      tddId: string,
    ) => Promise<{ data?: WorkOrder; status: number; message?: string }>;
  },
): Promise<ReadResult> {
  try {
    for (const tdd of tddId ? [tddId] : await io.listTdds()) {
      const r = await io.read(tdd);
      if (r.data) return { kind: "found", view: r.data, tddId: tdd };
      if (r.status !== 404)
        return {
          kind: "error",
          message: r.message ?? "The page could not be read.",
        };
    }
    return { kind: "missing" };
  } catch (e) {
    return { kind: "error", message: String(e) };
  }
}
