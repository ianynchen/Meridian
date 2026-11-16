import type { components } from "./generated/api";

export type RunOut = components["schemas"]["RunOut"];

/** Maximum draft attempts the API makes per run (shown to the user). */
const MAX_ATTEMPTS = 3;

/** The one line the document page shows about the latest agent run. */
export function runStatusText(run: RunOut | null): string {
  if (run === null) return "";
  if (run.state === "running") {
    return `The agent is drafting… (attempt ${run.attempts} of ${MAX_ATTEMPTS})`;
  }
  if (run.state === "failed") return `The draft failed: ${run.reason}`;
  return "";
}
