import { POLLED } from "./development";
import type { components } from "./generated/api";

export type WorkOrder = components["schemas"]["WorkOrderOut"];
type WalkLink = components["schemas"]["WalkLinkOut"];

const sha7 = (s: string | null) => (s ?? "").slice(0, 7);

/** The page reads again while the run is in a polled state or its brief is due. */
export function pollsWorkOrder(v: WorkOrder | null): boolean {
  return !!v && (POLLED.has(v.state) || v.brief_due);
}

/** What the Review brief section says besides the brief: why there is none, or that it is for an
 * older head. null: the brief is for the head. */
export function briefLine(v: WorkOrder): string | null {
  if (v.brief_failed !== null)
    return `The review brief failed: ${v.brief_failed}`;
  if (v.brief === null)
    return v.brief_due
      ? "The review brief waits for a slot."
      : "The review brief is written when the PR waits on you.";
  return v.brief.sha === v.head_sha
    ? null
    : `for ${sha7(v.brief.sha)}, the head is now ${sha7(v.head_sha)}`;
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
  // a pre-existing finding is not the PR's: the page lists it apart
  const own = v.findings.filter((f) => f.severity !== "pre_existing");
  const open = own.filter((f) => f.open).length;
  return { open, closed: own.length - open };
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
