import type { components } from "./generated/api";

type View = components["schemas"]["TicketsOut"];
type Ticket = components["schemas"]["WaveTicketOut"];

const plural = (n: number, one: string, many: string) =>
  `${n} ${n === 1 ? one : many}`;

/** The tickets question: "Make 5 tickets?", what a press does, the count at each target
 * ("3 in GitHub acme/orders"), and each skipped work order, name first, with its reason.
 * With no new ticket to make, a press still adds links and writes the comments. */
export function confirmLines(v: View): {
  title: string;
  lead: string;
  targets: string[];
  skipped: { name: string; id: string; reason: string }[];
} {
  const total = v.counts.reduce((n, c) => n + c.count, 0);
  return {
    ...(total === 0
      ? {
          title: "Update the tickets?",
          lead: "No new ticket: the run adds missing blocked-by links and writes the comments for moved, changed or removed work orders.",
        }
      : {
          title: `Make ${plural(total, "ticket", "tickets")}?`,
          lead: 'Each work order in a wave gets one ticket, with "blocked by" links that follow its needs.',
        }),
    targets: v.counts.map((c) => `${c.count} in ${c.name}`),
    skipped: v.skipped.map((s) => ({
      name: s.title,
      id: s.work_order,
      reason: s.reason,
    })),
  };
}

/** The status line: the progress while a run goes, then what it made and what failed. */
export function statusLine(v: View): string {
  const made = v.tickets.filter((t) => t.state === "made").length;
  if (v.running) return `Making tickets… ${made} of ${v.tickets.length}`;
  const failed = v.tickets.filter((t) => t.state === "failed");
  const done = `${plural(made, "ticket", "tickets")} made`;
  if (failed.length === 0) return `${done}.`;
  const which = failed
    // the line drops the HTTP status ("… (401)"); the Ticket cell keeps it
    .map(
      (t) =>
        `${t.title} ${t.work_order} (${t.error?.replace(/ \(\d{3}\)$/, "")})`,
    )
    .join("; ");
  return `${done}, ${failed.length} failed: ${which}. Press again to try the failed ${failed.length === 1 ? "one" : "ones"}.`;
}

/** Why "Make tickets" is off: the API's reason; with no view, no queue or a failed read. */
export function ticketsOff(
  v: View | null,
  queueBuilt: boolean,
  readFailed: boolean,
): string | null {
  if (v?.off_reason) return v.off_reason;
  if (!queueBuilt) return "No work queue yet";
  return readFailed ? "The tickets could not be read" : null;
}

/** The waves table gets its Ticket column when a work order has a ticket or a failure. */
export function showTicketColumn(v: View): boolean {
  return v.tickets.some((t) => t.state === "made" || t.state === "failed");
}

export type TicketCell =
  | {
      kind: "link";
      number: string;
      url: string;
      label: string; // the target for the accessible name: "acme/orders#41", "Plane BILL-7"
      oldUrl: string | null; // the old ticket, left open when the work order moved
    }
  | { kind: "failed"; reason: string }
  | null;

/** What a work order's Ticket cell shows: its ticket, its failure, or nothing. */
export function ticketCell(t: Ticket): TicketCell {
  if (t.state === "failed") return { kind: "failed", reason: t.error ?? "" };
  if (t.state !== "made" || !t.number || !t.url) return null;
  const github = t.target.startsWith("GitHub ");
  return {
    kind: "link",
    number: t.number,
    url: t.url,
    label: github
      ? `${t.target.slice("GitHub ".length)}${t.number}`
      : `${t.target.split(" ")[0]} ${t.number}`,
    oldUrl: t.left_open ? t.old_url : null,
  };
}
