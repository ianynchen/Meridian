/** The words and counts of the section "Decisions" of the work order page (MERIDIAN-223). The API
 * decides each result, what waits and why an act is off; this module selects and joins them. */
import type { components } from "./generated/api";

export type Decisions = components["schemas"]["DecisionsOut"];
export type DecisionFinding = components["schemas"]["DecisionFindingOut"];
type Result = Decisions["results"][number]["result"];
type Button = components["schemas"]["ButtonOut"];
type TagKind = components["schemas"]["TagOut"]["kind"];

/** The tag of each result. */
export const RESULT: Record<Result, { kind: TagKind; text: string }> = {
  obeyed: { kind: "ok", text: "obeyed" },
  not_obeyed: { kind: "you", text: "not obeyed" },
  deferred: { kind: "none", text: "deferred" },
  not_checked: { kind: "none", text: "not checked" },
};

const decisions = (n: number) => `${n} ${n === 1 ? "decision" : "decisions"}`;

const areIs = (n: number) => (n === 1 ? "is" : "are");

/** How many decisions the review checked, the results of those that the change touches, and how
 * many got no answer; null when no check gave an answer yet. */
export function leadLine(d: Decisions): string | null {
  const all = d.checked;
  if (all === 0)
    return d.failed === null ? "No decision applies to this module." : null;
  const count = (result: Result) =>
    d.results.filter((r) => r.result === result).length;
  const missed = count("not_checked");
  const touched = d.results.length - missed;
  const apply = `${all === 1 ? "applies" : "apply"} to this module.`;
  const read = missed > 0 ? `${all - missed} of the` : "the";
  const lines = [
    missed === all
      ? `${decisions(all)} ${apply}`
      : `The review checked the change against ${read} ${decisions(all)} that ${apply}`,
  ];
  if (touched > 0) {
    const counts = (["obeyed", "not_obeyed", "deferred"] as const)
      .filter((result) => count(result) > 0)
      .map((result) => {
        const n = count(result);
        const who = touched === 1 ? "it is" : `${n} ${areIs(n)}`;
        return `${who} ${RESULT[result].text}`;
      });
    lines.push(
      `${decisions(touched)} ${areIs(touched)} about code that the change touches: ${counts.join(", ")}.`,
    );
  }
  if (missed > 0)
    lines.push(
      `${decisions(missed)} ${missed === 1 ? "was" : "were"} not checked.`,
    );
  return lines.join(" ");
}

/** The decisions that the change does not touch; null when there is none. */
export function othersLine(d: Decisions): string | null {
  const n = d.others;
  if (n === 0) return null;
  const other = d.results.length > 0 ? "other " : "";
  const which = n === 1 ? `${other}decision is` : `${other}${n} decisions are`;
  return `The change does not touch what the ${which} about.`;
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
