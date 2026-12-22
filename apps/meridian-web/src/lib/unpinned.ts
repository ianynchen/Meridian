/** The words and rules of the view "Not pinned" (MERIDIAN-234): grouping, texts, requests. */
import type { components } from "./generated/api";
import { splitByKind } from "./promotion";

export type Row = components["schemas"]["UnpinnedRowOut"];
export type Proposal = NonNullable<Row["proposal"]>;
export type Pass = components["schemas"]["PassStateOut"];
export type Group = {
  key: string;
  heading: string;
  count: string;
  rows: Row[];
};

const NONE = "No proposal";
const UNREAD = "Not read yet";
const n = (k: number) => `${k} decision${k === 1 ? "" : "s"}`;

/** A row with a proposal that names something is "proposed"; a proposal that names nothing is
 * "No proposal"; no proposal at all is "Not read yet" (the pass has not reached it). */
export function groupRows(rows: Row[]): Group[] {
  const proposed = new Map<string, Row[]>();
  const none: Row[] = [];
  const unread: Row[] = [];
  for (const r of rows) {
    if (!r.proposal) unread.push(r);
    else if (r.proposal.applies.length === 0) none.push(r);
    else {
      const key = r.proposal.applies
        .map((a) => a.name)
        .sort()
        .join(", ");
      proposed.set(key, [...(proposed.get(key) ?? []), r]);
    }
  }
  const groups: Group[] = [...proposed]
    .sort(([a, x], [b, y]) => y.length - x.length || a.localeCompare(b))
    .map(([key, g]) => ({
      key,
      heading: `Proposed: applies to ${key}`,
      count: n(g.length),
      rows: g,
    }));
  for (const [heading, g] of [
    [NONE, none],
    [UNREAD, unread],
  ] as const)
    if (g.length)
      groups.push({ key: heading, heading, count: n(g.length), rows: g });
  return groups;
}

export const proposalLine = (p: Proposal): string =>
  `Proposed: domain ${p.domain}. "${p.reason}"`;

/** The button text, the running line, or null (nothing left to propose for). */
export function passLine(p: Pass): string | null {
  if (p.state === "running") return "The agent reads the decisions…";
  return p.left > 0 ? `Propose for ${p.left} decisions` : null;
}

/** The request that approves a proposal as it stands. */
export const approveBody = (p: Proposal) => ({
  ...splitByKind(
    p.applies.map((a) => a.id),
    p.applies,
  ),
  domain: p.domain,
});

export const withoutRow = (rows: Row[], id: string): Row[] =>
  rows.filter((r) => r.decision_id !== id);

/** The row that takes the focus when `id` leaves: the next one as shown, else the one
 * before it, else null. */
export function nextId(rows: Row[], id: string): string | null {
  const shown = groupRows(rows).flatMap((g) => g.rows);
  const i = shown.findIndex((r) => r.decision_id === id);
  return (shown[i + 1] ?? shown[i - 1])?.decision_id ?? null;
}
