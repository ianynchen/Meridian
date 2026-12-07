import type { components } from "./generated/api";

export type RunOut = components["schemas"]["RunOut"];

const WORDS: Record<string, [string, string]> = {
  draft: ["drafting", "draft"],
  revise: ["revising", "revision"],
  review: ["reviewing", "review"],
  extract: ["extracting features", "extraction"],
  detail: ["drafting details", "details draft"],
  describe: ["describing the current architecture", "description"],
  research: ["researching", "research"],
  "research-skip": ["checking which research is needed", "research check"],
  options: ["proposing options", "options"],
  design: ["running a design round", "design round"],
  "design-details": ["drafting the details", "details draft"],
  decisions: ["recording the decisions", "decision records"],
  "low-level-design": ["running a design round", "design round"],
  "system-review": ["reviewing all plans", "all-plans review"],
  plan: ["writing the plan", "plan run"],
  "plan-fix": ["fixing the blocking findings of the review", "fix run"],
  // of a low-level TDD (the planner) and of a plan (the coding agent, one for each work order)
  builder: ["listing what a builder would have to guess", "builder pass"],
  consistency: [
    "checking the round's changes against the document",
    "consistency pass",
  ],
};

/** The one line the document page shows about the latest agent run: a succeeded run
 * shows its result line (a narrow re-check's), if it has one. */
export function runStatusText(run: RunOut | null): string {
  if (run === null) return "";
  const [doing, noun] = WORDS[run.verb] ?? WORDS.draft;
  if (run.state === "running") return `The agent is ${doing}…`;
  if (run.state === "failed") return `The ${noun} failed: ${run.reason}`;
  // The review-fix loop starts its next run by itself (plan §5.5): say so in the gap.
  if (run.fix_loop_pending)
    return "The review-fix loop goes on: the next run starts by itself…";
  return run.result ?? "";
}

/** Whether the page keeps polling: a run is running, or the latest run is a builder or
 * consistency run, whose next run the runner starts when it ends (a poll in that gap sees no running run),
 * or a review whose explain session still writes the items' explanations, or whose owner
 * brief session still writes the owner brief, or a run of the review-fix loop of a plan,
 * which starts its next run when this one ends. */
export function keepsPolling(run: RunOut | null): boolean {
  return (
    run !== null &&
    (run.state === "running" ||
      run.verb === "builder" ||
      run.verb === "consistency" ||
      run.explain_pending ||
      run.owner_brief_pending ||
      run.fix_loop_pending)
  );
}
