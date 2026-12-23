/** The words and counts of the section "Decisions" of the work order page (MERIDIAN-223). The API
 * decides each result, what waits and why an act is off; this module selects and joins them. */
import type { components } from "./generated/api";

export type Decisions = components["schemas"]["DecisionsOut"];
export type DecisionFinding = components["schemas"]["DecisionFindingOut"];
type Result = Decisions["results"][number]["result"];
type Button = components["schemas"]["ButtonOut"];
type TagKind = components["schemas"]["TagOut"]["kind"];

/** The tag of each result, in the order of the counts. */
export const RESULT: Record<Result, { kind: TagKind; text: string }> = {
  obeyed: { kind: "ok", text: "obeyed" },
  not_obeyed: { kind: "you", text: "not obeyed" },
  deferred: { kind: "none", text: "deferred" },
  not_checked: { kind: "none", text: "not checked" },
};

const decisions = (n: number) => `${n} ${n === 1 ? "decision" : "decisions"}`;

/** What the review read, and the results of the decisions that the change touches; null when no
 * check gave an answer yet. */
export function leadLine(d: Decisions): string | null {
  if (d.checked === 0)
    return d.failed === null ? "No decision applies to this module." : null;
  const read =
    "The review read the change against each decision that applies to this module.";
  const n = d.results.length;
  if (n === 0) return read;
  const counts = (Object.keys(RESULT) as Result[]).flatMap((result) => {
    const count = d.results.filter((r) => r.result === result).length;
    if (count === 0) return [];
    const who = n === 1 ? "it is" : `${count} ${count === 1 ? "is" : "are"}`;
    return [`${who} ${RESULT[result].text}`];
  });
  return `${read} ${decisions(n)} ${n === 1 ? "is" : "are"} about code that the change touches: ${counts.join(", ")}.`;
}

/** The decisions that the change does not touch; null when there is none. */
export function othersLine(d: Decisions): string | null {
  const n = d.others;
  if (n === 0) return null;
  const more = d.results.length > 0 ? "more " : "";
  return n === 1
    ? `1 ${more}decision applies to this module. The change does not touch what it is about.`
    : `${n} ${more}decisions apply to this module. The change does not touch what they are about.`;
}

/** The tag in the head of the page; null when no finding waits. */
export function waitingLine(d: Decisions | null): string | null {
  const n = new Set(
    d?.findings.filter((f) => f.waits).map((f) => f.decision_id),
  ).size;
  return n === 0
    ? null
    : `${decisions(n)} ${n === 1 ? "waits" : "wait"} on you`;
}

/** Why a person cannot act on the finding now, or null. The acts can be on for another finding
 * while the agent acts on this one first; the API refuses with the same words. */
export const actsOff = (acts: Button, f: DecisionFinding): string | null =>
  acts.why ?? (f.waits ? null : "The agent works on the findings first.");
