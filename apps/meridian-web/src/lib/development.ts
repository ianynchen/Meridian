import type { components } from "./generated/api";

type View = components["schemas"]["DevelopmentOut"];
type Row = components["schemas"]["DevelopmentRunOut"];
type Start = components["schemas"]["StartCheckOut"];
type Queue = components["schemas"]["QueueOut"];
type Entry = components["schemas"]["QueueEntryOut"];

const TIERS = ["small", "standard", "complex"] as const;
// The stored component of an integration work order (spec "The work queue").
const INTEGRATION = "integration";

const key = (r: { plan_id: string; work_order: string }) =>
  `${r.plan_id} ${r.work_order}`;

/** The "Start wave N" question: the work orders that the start runs (as the API's
 * `to_start`: a work order of the wave that is not built by hand, not complete and has
 * no run), counted by tier: "3 work orders start: 2 small, 1 complex." */
export function startLines(v: View, q: Queue): { title: string; lead: string } {
  const wave = v.start.wave;
  const tiers = new Map(
    q.waves.flatMap((w) => w.entries).map((e) => [key(e), e.tier]),
  );
  const starts = v.runs.filter(
    (r) =>
      r.wave === wave &&
      // of an integration work order with no run, this text says that it is built by hand
      !(r.component === INTEGRATION && r.tag.text === "not built yet") &&
      r.tag.kind !== "ok" &&
      r.state === null,
  );
  // the API starts a work order with no tier as standard
  const tierOf = (r: Row) => tiers.get(key(r)) ?? "standard";
  const counts = TIERS.map(
    (t) => [t, starts.filter((r) => tierOf(r) === t).length] as const,
  )
    .filter(([, n]) => n > 0)
    .map(([t, n]) => `${n} ${t}`);
  const n = starts.length;
  return {
    title: `Start wave ${wave}?`,
    lead: `${n} work ${n === 1 ? "order starts" : "orders start"}: ${counts.join(", ")}.`,
  };
}

/** The status line after the first start: "2 of 2 running, 1 waiting for a slot. …". */
export function statusLine(v: View): string {
  if (v.started_from === null) return "";
  const slots = `${v.running} of ${v.parallel} running`;
  const line = v.waiting
    ? `${slots}, ${v.waiting} waiting for a slot. A slot is free again when a run ends.`
    : `${slots}.`;
  return v.paused ? `Development is paused. ${line}` : line;
}

export const POLLED = new Set([
  "waiting",
  "coding",
  "coded",
  "review",
  "fixing",
  "gate",
  "pr_review",
  "pr_brief",
  "pr_decisions",
]);

/** The page reads the view again while a run codes, waits, is reviewed, fixes, is in the gate or
 * is in the PR review, the review brief or the check against the decisions, and while a start check
 * is due, waits or runs. After it Meridian starts the next wave itself, a moment later: while that
 * wave can start and has no run, the page reads on too. */
export function polls(v: View | null): boolean {
  if (!v) return false;
  return (
    v.runs.some((r) => POLLED.has(r.state ?? "")) ||
    v.starts.some(goes) ||
    (v.started_from !== null && !v.paused && v.start.on)
  );
}

/** Meridian has not begun the check yet; it begins none while development is paused. */
const begins = (s: Start) => s.state === "due" || s.state === "waiting";

/** The check has no result yet. */
const goes = (s: Start) => begins(s) || s.state === "running";

/** The line of a start check: the API's; one that a pause holds says what the owner must press. */
export function startText(s: Start, paused: boolean): string {
  return paused && begins(s)
    ? `${s.text} after you press Resume development`
    : s.text;
}

/** What follows when the owner continues without the start check. */
export function skipLine(v: View, s: Start): string {
  const end = `on a ${s.branch} that does not start.`;
  if (v.start.wave === null)
    return `No wave is left to start. The work ends ${end}`;
  const others = v.starts
    .filter((o) => o.repo_id !== s.repo_id && (o.state === "red" || goes(o)))
    .map((o) => o.repo);
  if (others.length === 0) return `The next wave starts ${end}`;
  const names = [others.slice(0, -1).join(", "), others.at(-1)]
    .filter(Boolean)
    .join(" and ");
  return `The next wave then waits only for ${names}. It starts ${end}`;
}

/** The waves table gets its Development column when a run exists. */
export function showDevColumn(v: View | null): boolean {
  return !!v?.runs.some((r) => r.run_id !== null);
}

/** Why the tier of a work order is off: it has a run that is not merged or closed (the API
 * refuses the change then too). */
export function tierOff(v: View | null, e: Entry): string | null {
  const run = v?.runs.find((r) => key(r) === key(e));
  return run?.state && run.state !== "merged" && run.state !== "closed"
    ? "The run has started"
    : null;
}

/** The line under a work order's tag: the API's line; for a coding or fixing run, the minutes of its
 * session (at `now`, the time of the read) and its commits after it:
 * "small · haiku · 12 min · 2 commits". */
export function codingLine(r: Row, now: number): string | null {
  if ((r.state !== "coding" && r.state !== "fixing") || !r.started_at)
    return r.tag.why;
  const min = Math.max(0, Math.floor((now - Date.parse(r.started_at)) / 60000));
  const commits = r.commits
    ? ` · ${r.commits} commit${r.commits === 1 ? "" : "s"}`
    : "";
  return `${r.tag.why} · ${min} min${commits}`;
}

/** The design gap's item on the low-level TDD page. */
export function gapHref(r: Row): string | null {
  return r.gap_document_id && r.gap_thread_id
    ? `/documents/${r.gap_document_id}#item-${r.gap_thread_id}`
    : null;
}

/** The PR of an open run, or of one in its PR review, its review brief or its decision check. */
export function prHref(r: Row): string | null {
  return r.state === "pr_open" ||
    r.state === "pr_review" ||
    r.state === "pr_brief" ||
    r.state === "pr_decisions"
    ? (r.pr_url ?? null)
    : null;
}
