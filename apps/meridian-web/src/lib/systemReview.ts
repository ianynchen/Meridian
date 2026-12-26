import type { components } from "./generated/api";

type ComponentsOut = components["schemas"]["ComponentsOut"];
type Review = components["schemas"]["SystemReviewOut"];
type Finding = components["schemas"]["PlanFindingOut"];
type DocRef = components["schemas"]["DocRefOut"];

export type TagWords = { kind: "ok" | "work" | "you" | "none"; text: string };
export type Line = { text: string; href: string };

/** The id of the part on the Plans page; the lines about the review link to it. */
export const PART = "system-review";
/** The words of a finding's origin line that link to the part. */
export const REVIEW_WORDS = "review of all plans";

const MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(" ");
const pad = (n: number) => String(n).padStart(2, "0");
const plural = (n: number, one: string, many: string) =>
  `${n} ${n === 1 ? one : many}`;

/** "7 Dec", in the local time. */
export function dayOf(iso: string): string {
  const d = new Date(iso);
  return `${d.getDate()} ${MONTHS[d.getMonth()]}`;
}

/** "7 Dec, 14:21", in the local time. */
export function reviewedAt(iso: string): string {
  const d = new Date(iso);
  return `${dayOf(iso)}, ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

const blocking = (r: Review) => r.open.filter((f) => f.gates).length;

/** A review that read the current plans: one succeeded, and no document changed after it. */
const current = (r: Review | null) =>
  !!r?.reviewed_at && r.state !== "out-of-date" && r.changed.length === 0;

/** "Meridian API plan"; the integration plan only by its type. */
export function docLabel(d: DocRef): string {
  return d.name.toLowerCase() === d.document_type.toLowerCase()
    ? d.document_type
    : `${d.name} ${d.document_type}`;
}

export function ratingTag(f: Finding): TagWords {
  return { kind: f.gates ? "you" : "none", text: f.rating ?? "no rating" };
}

/** A closed finding: "fixed" (accepted) or "rejected". */
export function closedTag(f: Finding): TagWords {
  if (f.state === "accepted") return { kind: "ok", text: "fixed" };
  return { kind: "none", text: f.state };
}

/** The confirmation's first paragraph, with the counts that the run will read. */
export function confirmLine(data: ComponentsOut): string {
  const { dependencies, scenarios } = data.system_review_ready;
  return `An agent reads the ${plural(dependencies, "dependency", "dependencies")} between the ${plural(data.components.length, "component", "components")} and the ${plural(scenarios, "system scenario", "system scenarios")}, in one run. It writes each finding on the document that must change: a low-level TDD, a plan, the TDD or the integration plan. Those documents stay ratified.`;
}

export type ReviewLines = {
  failed: string | null;
  running: string | null;
  reviewed: string | null;
  tag: TagWords | null;
  counts: string | null;
  changed: DocRef[];
  groups: {
    id: string;
    href: string;
    name: string;
    meta: string;
    findings: Finding[];
  }[];
  closed: string | null;
  button: { text: string; off: string | null } | null;
};

/** The Plans page's part "Review of all plans" (spec "The pages"), in each state of the
 * review; null with no integration plan, which the review reads. */
export function systemReviewLines(data: ComponentsOut): ReviewLines | null {
  const r = data.system_review;
  if (!data.integration_plan || !r) return null;
  const ready = data.system_review_ready;
  const running = r.state === "running";
  const shown = !running && r.reviewed_at !== null; // the last succeeded review
  const outdated = shown && !current(r);
  const n = blocking(r);
  const read = `${plural(r.dependencies, "dependency", "dependencies")} and ${plural(r.scenarios, "scenario", "scenarios")} read`;
  const groups: ReviewLines["groups"] = [];
  if (shown && !outdated)
    for (const f of r.open) {
      const g = groups.find((x) => x.id === f.document_id);
      if (g) g.findings.push(f);
      else
        groups.push({
          id: f.document_id,
          href: `/documents/${f.document_id}`,
          name: f.document_name,
          meta: [
            ...(f.document_name.toLowerCase() === f.document_type.toLowerCase()
              ? []
              : [f.document_type]),
            f.document_state,
          ].join(" · "),
          findings: [f],
        });
    }
  return {
    failed:
      r.state === "failed" && r.failed_reason
        ? `The last review failed: ${r.failed_reason}.`
        : null,
    running: running ? "The agent is reviewing all plans." : null,
    reviewed: shown ? `Reviewed ${reviewedAt(r.reviewed_at as string)}` : null,
    tag: !shown
      ? null
      : outdated
        ? { kind: "work", text: "out of date" }
        : n > 0
          ? { kind: "you", text: `${n} block Ratify` }
          : r.open.length === 0
            ? { kind: "ok", text: "no finding open" }
            : null,
    counts:
      !shown || outdated
        ? null
        : r.open.length > 0
          ? `${plural(r.open.length, "finding", "findings")} open · ${read}`
          : read,
    changed: outdated ? r.changed : [],
    groups,
    closed:
      shown && !outdated && r.closed.length > 0
        ? plural(r.closed.length, "closed finding", "closed findings")
        : null,
    button: running
      ? null
      : {
          text: outdated ? "Review all plans again" : "Review all plans",
          off: ready.ready ? null : `${ready.reason}.`,
        },
  };
}

/** The first cause that holds, while the integration plan's latest revision is not ratified
 * (spec "The Work queue section"); with no integration plan, only once the queue has
 * entries (`queued`). */
export function readinessLine(
  data: ComponentsOut,
  queued = false,
): Line | null {
  const plan = data.integration_plan;
  const not = (cause: string, href = `#${PART}`) => ({
    text: `Not ready to start: ${cause}`,
    href,
  });
  if (!plan)
    return queued
      ? not("the integration plan is not written.", "#integration-plan")
      : null;
  if (plan.state === "ratified") return null;
  const r = data.system_review;
  if (!r?.reviewed_at) return not("the plans are not reviewed together.");
  if (!current(r)) return not("the review of all plans is out of date.");
  const n = blocking(r);
  if (n > 0)
    return not(
      `${plural(n, "blocking finding", "blocking findings")} of the review of all plans ${n === 1 ? "is" : "are"} open.`,
    );
  return not("the integration plan is not ratified.", `/documents/${plan.id}`);
}

/** The line of "Before the work can start" about the review, until the integration plan is
 * ratified; none after a current review with no blocking finding open. */
export function reviewProblem(data: ComponentsOut): Line | null {
  const plan = data.integration_plan;
  if (!plan || plan.state === "ratified") return null;
  const r = data.system_review;
  const href = `#${PART}`;
  if (!current(r))
    return { text: "The plans are not reviewed together.", href };
  const n = blocking(r as Review);
  if (n === 0) return null;
  return {
    text: `${plural(n, "blocking finding", "blocking findings")} of the review of all plans ${n === 1 ? "is" : "are"} open.`,
    href,
  };
}
