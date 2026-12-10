import type { components } from "./generated/api";
import { workOrderParts } from "./needs";

type Queue = components["schemas"]["QueueOut"];
type Wave = components["schemas"]["WaveOut"];
type Entry = components["schemas"]["QueueEntryOut"];
type Preview = components["schemas"]["QueuePreviewOut"];
type Reason = components["schemas"]["NotInQueueOut"]["reason"];

/** The reasons in words, in the order the page lists them: the nearest to done first. */
const REASONS: [Reason, string][] = [
  ["plan-not-ratified", "the plan is not ratified"],
  ["no-plan", "no plan"],
  ["low-level-not-ratified", "the low-level TDD is not ratified"],
  ["no-low-level", "no low-level TDD"],
  ["the integration plan is not ratified", "not ratified"],
  ["no integration plan", "not written"],
];

// The stored component of an integration work order (spec "The work queue").
const INTEGRATION = "integration";

const NUMBERED = /^(.*?)(\d+)$/;

const plural = (n: number, one: string, many: string) =>
  `${n} ${n === 1 ? one : many}`;

/** "A, B and C". */
function and(names: string[]): string {
  return names.length < 2
    ? names.join("")
    : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;
}

/** The names of `items` under each reason, in the order of REASONS. */
function byReason(
  items: { name: string; reason: Reason }[],
): [string, string[]][] {
  return REASONS.map(([reason, words]): [string, string[]] => [
    words,
    items.filter((i) => i.reason === reason).map((i) => i.name),
  ]).filter(([, names]) => names.length > 0);
}

/** The count part of a wave's header: "2 work orders, can run at the same time". */
export function waveHeader(w: Wave): string {
  const k = w.entries.length;
  return `${plural(k, "work order", "work orders")}${k > 1 ? ", can run at the same time" : ""}`;
}

/** What the page shows after a work order's tier: that the owner set it, else the plan's
 * reason, else nothing. */
export function tierNote(e: Entry): string {
  return e.tier_set ? "set by you" : (e.tier_reason ?? "");
}

/** Work-order ids as one short line: a run of three or more by its ends, and an id with the
 * prefix of the one before it by its number only: "WO-PRI4-01, 02, 10", "WO-PRI5-01 to 13".
 * A need on another component comes as `COMP/WO`; the work-order id alone names it. */
export function woRange(ids: string[]): string {
  let prefix = "";
  return workOrderParts(ids.map((id) => id.slice(id.indexOf("/") + 1)))
    .map((p) => {
      const m = p.id && !p.label ? NUMBERED.exec(p.id) : null;
      if (!m) return p.text;
      const text = m[1] === prefix ? m[2] : p.text;
      prefix = m[1];
      return text;
    })
    .join("");
}

/** One line of "Waiting": who waits (`who`, in bold on the page), for what, their work
 * orders, the work orders they wait on (`waitsOn`, for "waits-on"), and the documents that
 * fix the cause. */
export type WaitingLine = {
  who: string;
  what: string;
  workOrders: string;
  waitsOn: string;
  fixes: { id: string; text: string }[];
};

const byNumber = (a: string, b: string) =>
  a.localeCompare(b, "en", { numeric: true });

/** The waiting groups as lines: the groups of one component and kind join their subjects
 * ("… wait for a low-level TDD of Meridian store and Document model"). */
export function waitingLines(q: Queue): WaitingLine[] {
  const names = new Map(q.plans.map((p) => [p.id, p.name]));
  names.set(INTEGRATION, "integration plan");
  const merged = new Map<string, Queue["waiting"]>();
  for (const g of q.waiting) {
    const key = `${g.component} ${g.kind}`;
    merged.set(key, [...(merged.get(key) ?? []), g]);
  }
  return [...merged.values()].map((groups) => {
    const { kind, component_name } = groups[0];
    const workOrders = groups.flatMap((g) => g.work_orders).sort(byNumber);
    const subjects = and([...new Set(groups.map((g) => g.subject_name))]);
    const n = workOrders.length;
    const waits = n === 1 ? "waits" : "wait";
    const waitedOn = groups.map((g) => g.subject.split("/"));
    const what = {
      "no-low-level": `a low-level TDD of ${subjects}`,
      "low-level-not-ratified": `a ratified low-level TDD of ${subjects}`,
      "no-plan": `a plan of ${subjects}`,
      "plan-not-ratified": `a ratified plan of ${subjects}`,
      // the API gives the whole wait in words
      "wait-not-queued": subjects,
      gap: and(
        groups.map((g) => {
          const built = g.subject.replace(
            /^no (.+?) builds /,
            "a $1 that builds ",
          );
          if (g.provider_name) return `${built} in ${g.provider_name}`;
          // a queue stored before the gap kept its provider gives no name
          return built.endsWith(": provider not known")
            ? `${built}; set it in the TDD`
            : built;
        }),
      ),
      "waits-on": `work orders of ${and(
        [...new Set(waitedOn.map(([c]) => c))].map(
          (c) => `the ${names.get(c) ?? c}`,
        ),
      )} that are waiting`,
    }[kind];
    const fixes = new Map<string, string>();
    for (const g of groups) {
      if (!g.document_id) continue;
      fixes.set(
        g.document_id,
        {
          "no-low-level": `Start the low-level ${groups.length > 1 ? "TDDs" : "TDD"} on the TDD page`,
          "low-level-not-ratified": `Open the ${g.subject_name} low-level TDD`,
          "no-plan": `Start the plan on the ${g.subject_name} low-level TDD`,
          "plan-not-ratified": `Open the ${g.subject_name} plan`,
          gap: g.provider_name
            ? `Open the ${g.provider_name} low-level TDD`
            : "Open the TDD",
        }[kind] ?? "Open the document",
      );
    }
    return {
      who: `${plural(n, "work order", "work orders")} of the ${groups[0].component === INTEGRATION ? "integration plan" : component_name}`,
      // a gap text that is not "no … builds …" (an unknown provider) is said as it is
      what: what
        ? `${waits} for ${what}`
        : `${waits}: ${groups.map((g) => g.subject).join("; ")}`,
      workOrders: woRange(workOrders),
      waitsOn:
        kind === "waits-on"
          ? woRange(waitedOn.map(([, wo]) => wo).sort(byNumber))
          : "",
      fixes: [...fixes].map(([id, text]) => ({ id, text })),
    };
  });
}

/** The confirmation's count line and its list of the components that are not in the queue,
 * from what the build will read (the preview). */
export function confirmLines(p: Preview): {
  lead: string;
  groups: string[];
} {
  const out = p.not_in_queue;
  const m = p.components;
  if (out.length === 0)
    return { lead: `All ${m} components have a ratified plan.`, groups: [] };
  return {
    lead: `${m - out.length} of ${m} components have a ratified plan. These are not in the queue:`,
    groups: byReason(out).map(
      ([words, names]) => `${names.join(", ")}: ${words}`,
    ),
  };
}

const pad = (n: number) => String(n).padStart(2, "0");

/** "today at 14:40", or "on 5 December 2026 at 09:05", in the local time. */
function when(iso: string, now: Date): string {
  const d = new Date(iso);
  const time = `at ${pad(d.getHours())}:${pad(d.getMinutes())}`;
  if (d.toDateString() === now.toDateString()) return `today ${time}`;
  const date = d.toLocaleDateString("en-GB", {
    day: "numeric",
    month: "long",
    year: "numeric",
  });
  return `on ${date} ${time}`;
}

/** "Built today at 14:40 from 3 ratified plans: …, and the ratified integration plan.
 * Not in the queue: … (no plan); …". */
export function builtLine(q: Queue, now = new Date()): string {
  const n = q.plans.length;
  const from = `Built ${when(q.built_at, now)} from ${plural(n, "ratified plan", "ratified plans")}${
    n ? `: ${q.plans.map((p) => p.name).join(", ")}` : ""
  }.`;
  const integration = [...q.waves.flatMap((w) => w.entries), ...q.waiting].some(
    (e) => e.component === INTEGRATION,
  );
  const out = byReason(q.not_in_queue)
    .map(([words, names]) => `${and(names)} (${words})`)
    .join("; ");
  const built = integration
    ? `${from.slice(0, -1)}, and the ratified integration plan.`
    : from;
  return out ? `${built} Not in the queue: ${out}.` : built;
}

/** The status line after a build: it is built, then what the rebuild changed. */
export function builtStatus(notes: string[]): string {
  return ["The work queue is built.", ...notes.map((n) => `${n}.`)].join(" ");
}
