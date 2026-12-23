/** The words and rules of the view "Not pinned" (MERIDIAN-234): grouping, texts, requests. */
import { BOTH, type Choice, choiceBody } from "./applies";
import type { components } from "./generated/api";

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
  return p.left > 0 ? `Propose for ${n(p.left)}` : null;
}

/** The choice that a row starts with: what the proposal names, and both readers. */
export const startChoice = (p: Proposal | null): Choice => ({
  applies: p?.applies.map((a) => a.id) ?? [],
  readers: BOTH,
});

/** The request that approves a proposal as it stands. */
export const approveBody = (p: Proposal) => ({
  ...choiceBody(startChoice(p), p.applies),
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

/** True when the proposal names something: the row has Approve and Change; else Choose. */
export const hasProposal = (r: Row): boolean =>
  (r.proposal?.applies.length ?? 0) > 0;

/** What the page shows for the open form and the refusal, read from the current rows (a
 * poll replaces the row objects, so a row is found by its id). `failed.id` is a decision id. */
export function formState(
  rows: Row[],
  openId: string | null,
  failed: { id: string; text: string } | null,
  busy: boolean,
) {
  const open = rows.find((r) => r.decision_id === openId) ?? null;
  return {
    open,
    off: busy || open !== null,
    formError: open && failed?.id === open.decision_id ? failed.text : "",
    rowError: (id: string): string =>
      failed?.id === id && open?.decision_id !== id ? failed.text : "",
  };
}

/** The Domain field's start value: the proposal's domain when it is settled, else the
 * decision's own; when that is not active, the first active one; with none, "". */
export function startDomain(r: Row, active: string[]): string {
  const p = r.proposal;
  const want = p && !p.domain_open ? p.domain : r.domain;
  return active.includes(want) ? want : (active[0] ?? "");
}
