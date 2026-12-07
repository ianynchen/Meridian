/**
 * The systems pages' words (MERIDIAN-139). The API computes every state, tag, need and
 * the Scan button; this module only selects and joins what it gave.
 */
import type { components } from "./generated/api";

type Repo = components["schemas"]["RepoOut"];
type Detail = components["schemas"]["SystemDetailOut"];
type Overview = components["schemas"]["SystemOverviewOut"];
export type Tag = components["schemas"]["TagOut"];

const plural = (n: number, one: string, many: string) =>
  `${n} ${n === 1 ? one : many}`;

/** "A", "A and B", "A, B and C". */
function and(names: string[]): string {
  return names.length < 2
    ? names.join("")
    : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}

/** A repo's state tag, with its reason under it (spec "State tags"). */
export function stateTag(repo: Repo): Tag {
  return repo.tag;
}

/** The tags after a system's name in the list. */
export function listTags(system: Overview): Pick<Tag, "kind" | "text">[] {
  return system.tags.map(({ kind, text }) => ({ kind, text }));
}

/** The confirmation of a scan: the repos that need one, with their reasons, and the
 * repos that stay as they are. */
export function confirmLines(detail: Detail): {
  title: string;
  repos: { url: string; reason: string }[];
  unchanged: string | null;
} {
  const repos = detail.repos.flatMap((r) =>
    r.need ? [{ url: r.url, reason: r.need }] : [],
  );
  const stay = detail.repos.filter((r) => !r.need).map((r) => r.url);
  return {
    title: `Scan ${plural(repos.length, "repo", "repos")} now?`,
    repos,
    unchanged: stay.length
      ? `${and(stay)} ${stay.length === 1 ? "stays as it is" : "stay as they are"}.`
      : null,
  };
}

const active = (r: Repo) => r.state === "queued" || r.state === "scanning";

/** True while a repo is queued or scanning: the page reads the system again. */
export function pollWhile(detail: Detail): boolean {
  return detail.repos.some(active);
}

/** The status line while a scan runs, or null. */
export function runningLine(detail: Detail): string | null {
  const n = detail.repos.filter(active).length;
  if (n === 0) return null;
  const order = n === 1 ? "" : ", one after the other";
  return `Scanning ${plural(n, "repo", "repos")}${order}. You can leave this page; the scan goes on.`;
}

const pad = (n: number) => String(n).padStart(2, "0");

/** "6 Dec, 16:40", in the local time. */
export function scanTime(iso: string): string {
  const d = new Date(iso);
  const day = d.toLocaleDateString("en-GB", { day: "numeric", month: "short" });
  return `${day}, ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** The muted line of a system in the list: its repos and the last scan time. */
export function metaLine(system: Overview): string {
  const parts = system.repos.map((r) => r.url);
  if (system.last_scan_at)
    parts.push(`last scan ${scanTime(system.last_scan_at)}`);
  return parts.length ? parts.join(" · ") : "No repos yet";
}
