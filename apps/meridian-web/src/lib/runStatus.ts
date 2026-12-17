import type { components } from "./generated/api";

export type RunOut = components["schemas"]["RunOut"];

/** The one line the document page shows about the latest agent run: a succeeded run
 * shows its result line (a narrow re-check's), if it has one. */
export function runStatusText(run: RunOut | null): string {
  if (run === null) return "";
  if (run.state === "running") return `The agent is ${run.doing}…`;
  if (run.state === "failed") return `The ${run.noun} failed: ${run.reason}`;
  // The review-fix loop starts its next run by itself (plan §5.5): say so in the gap.
  if (run.fix_loop_pending)
    return "The review-fix loop goes on: the next run starts by itself…";
  return run.result ?? "";
}

/** Whether the page keeps polling: a run is running, or the runner starts the next run by
 * itself when the latest run ends (a poll in that gap sees no running run),
 * or a review whose explain session still writes the items' explanations, or whose owner
 * brief session still writes the owner brief, or a run of the review-fix loop of a plan,
 * which starts its next run when this one ends. */
export function keepsPolling(run: RunOut | null): boolean {
  return (
    run !== null &&
    (run.state === "running" ||
      run.next_follows ||
      run.explain_pending ||
      run.owner_brief_pending ||
      run.fix_loop_pending)
  );
}
