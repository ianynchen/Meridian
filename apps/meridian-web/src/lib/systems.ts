/**
 * The Systems pages' words (MERIDIAN-139). The API computes every state, tag, need and
 * the Scan button; this module only selects and joins what it gave.
 */
import type { components } from "./generated/api";
import type { createApi } from "./generated/client";

type Repo = components["schemas"]["RepoOut"];
type Detail = components["schemas"]["ReposOut"];
type Overview = components["schemas"]["SystemOverviewOut"];
export type Tag = components["schemas"]["TagOut"];

const plural = (n: number, one: string, many: string) =>
  `${n} ${n === 1 ? one : many}`;

/** A repo as people read it: no `https://` and no trailing `.git`; an SSH URL stays as it
 * is, since its form says how Git reaches it. */
export function displayUrl(url: string): string {
  return url.startsWith("https://")
    ? url.slice("https://".length).replace(/\.git$/, "")
    : url;
}

/** The name a new repo takes when its Name is left empty: the API's `name_from_url` (the
 * URL's last part, lower-case, without `.git`); empty while there is no URL. */
export function proposedName(url: string): string {
  if (!url) return "";
  const last = url.replace(/\/+$/, "").toLowerCase().split(/[/:]/).pop() ?? "";
  const name = last.replace(/\.git$/, "").replace(/[^a-z0-9-]+/g, "-");
  return name.replace(/^-+|-+$/g, "") || "repo";
}

/** The visible text of a link: whole when short ("github.com/acme/orders/issues"), else
 * the host and its last meaningful part ("plane.acme.dev/…/BILL"). */
export function linkText(url: string): string {
  const [host, ...parts] = url
    .replace(/^https?:\/\//, "")
    .split("/")
    .filter(Boolean);
  if (parts.length <= 3) return [host, ...parts].join("/");
  const last = parts[parts.length - 1] === "issues" ? parts.length - 2 : -1;
  return `${host}/…/${parts.at(last)}`;
}

/** A repo's state tag, with its reason under it (spec "State tags"): the API's tag, with
 * "main moved" alone (the commits are in their own columns). */
export function stateTag(repo: Repo): Tag {
  const why = repo.tag.why?.startsWith("main moved")
    ? "main moved"
    : repo.tag.why;
  return { ...repo.tag, why };
}

/** The text lines of a JSON value, each one once (the page uses a line as its key). */
const lines = (value: unknown): string[] => [
  ...new Set(
    [value]
      .flat()
      .filter((v): v is string => typeof v === "string" && v !== ""),
  ),
];

/** The last scan's proposal of a check command and a start command. Its fields are JSON that an agent wrote, so
 * each one is read only as the type it must have; an empty command is no command. */
export function proposedCheck(repo: Repo): {
  command: string | null;
  start: string | null;
  hasCi: boolean;
  why: string[];
  unsure: string[];
} {
  const p = repo.check_proposed ?? {};
  return {
    command: lines(p.command)[0] ?? null,
    start: lines(p.start_command)[0] ?? null,
    hasCi: p.has_ci === true,
    why: lines(p.why),
    unsure: lines(p.unsure),
  };
}

/** A repo's check command with the API's tag: the confirmed one, else the proposed one.
 * `other` is what the last scan proposes when the owner confirmed another command. */
export function checkLine(repo: Repo): {
  command: string | null;
  tag: Tag;
  other: string | null;
} {
  const proposed = proposedCheck(repo).command;
  return {
    command: repo.check_command ?? proposed,
    tag: repo.check.tag,
    other: repo.check.other ? proposed : null,
  };
}

/** A repo's start command, as `checkLine`; before the first confirmation the proposed one is in
 * `command` only. */
export function startLine(repo: Repo): {
  command: string | null;
  other: string | null;
} {
  const proposed = proposedCheck(repo).start;
  return repo.check_confirmed_at === null
    ? { command: repo.start_command ?? proposed, other: null }
    : {
        command: repo.start_command,
        other: repo.check.start_other ? proposed : null,
      };
}

/** The file name of an exported document: a module path's `/` would be cut by the browser. */
export function exportName(name: string): string {
  return `${name.replaceAll("/", "-")}.md`;
}

/** The tags after a system's name in the list. */
export function listTags(system: Overview): Pick<Tag, "kind" | "text">[] {
  return system.tags.map(({ kind, text }) => ({ kind, text }));
}

/** The muted line under a system in the list: its modules and their repos, in the API's
 * order ("2 modules in 1 repo: Orders API, Orders worker"). */
export function metaLine(system: Pick<Overview, "members">): string {
  const names = system.members.map((m) => m.module.name);
  if (names.length === 0) return "No modules yet";
  const repos = new Set(
    system.members.flatMap((m) => (m.repo ? [m.repo.id] : [])),
  ).size;
  return `${plural(names.length, "module", "modules")} in ${plural(repos, "repo", "repos")}: ${names.join(", ")}`;
}

/** The confirmation of a scan: the repos that need one, with their reasons, and each repo
 * that stays as it is, with its state. */
export function confirmLines(detail: Detail): {
  title: string;
  repos: { url: string; reason: string }[];
  unchanged: string | null;
} {
  const repos = detail.repos.flatMap((r) =>
    r.need ? [{ url: displayUrl(r.url), reason: r.need }] : [],
  );
  const stay = detail.repos
    .filter((r) => !r.need)
    .map((r) => {
      const { kind, text, why } = stateTag(r);
      const url = displayUrl(r.url);
      return kind === "ok"
        ? `${url} is ${text}.`
        : `${url} ${text}${why ? ` (${why})` : ""}; it is not scanned.`;
    });
  return {
    title: `Scan ${plural(repos.length, "repo", "repos")} now?`,
    repos,
    unchanged: stay.length ? stay.join(" ") : null,
  };
}

const active = (r: Repo) => r.state === "queued" || r.state === "scanning";

/** True while a repo is queued or scanning, or its check command is being proposed: the page
 * reads the system again. */
export function pollWhile(detail: Detail): boolean {
  return detail.repos.some((r) => active(r) || r.check.proposing);
}

/** The status line while a scan runs, or null. */
export function runningLine(detail: Detail): string | null {
  const n = detail.repos.filter(active).length;
  if (n === 0) return null;
  const order = n === 1 ? "" : ", one after the other";
  return `Scanning ${plural(n, "repo", "repos")}${order}. You can leave this page; the scan goes on.`;
}

const pad = (n: number) => String(n).padStart(2, "0");

/** "6 Dec", in the local time (as the API writes a day). */
export function shortDay(iso: string): string {
  return new Date(iso).toLocaleDateString("en-GB", {
    day: "numeric",
    month: "short",
  });
}

/** "6 Dec, 16:40", in the local time. */
export function scanTime(iso: string): string {
  const d = new Date(iso);
  return `${shortDay(iso)}, ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** The planned modules of a planned system ("2 planned modules: a, b."); empty for none. */
export function plannedLine(names: string[]): string {
  if (names.length === 0) return "";
  return `${plural(names.length, "planned module", "planned modules")}: ${names.join(", ")}.`;
}

/** The line on a TDD's page about its planned entries; empty when there is none to show. */
export function placementLine(
  p: components["schemas"]["PlacementOut"],
): string {
  if (p.state === "waiting")
    return p.error
      ? `Systems: Meridian could not add the planned entries (${p.error}). It tries again.`
      : "Systems: Meridian adds the planned system and modules…";
  if (p.state === "done" && p.entries > 0)
    return `Systems: Meridian made ${p.entries} planned ${p.entries === 1 ? "entry" : "entries"} in Systems`;
  return "";
}

/** The repos as the choices of the Give the repo list: the repo that has the planned name first. */
export function repoChoices(
  repos: { id: string; name: string }[],
  plannedRepo: string | null | undefined,
): { value: string; label: string }[] {
  const named = repos.filter((r) => r.name === plannedRepo);
  return [...named, ...repos.filter((r) => r.name !== plannedRepo)].map(
    (r) => ({
      value: r.id,
      label: r.name,
    }),
  );
}

/** The modules that wait on the owner: those whose tag is a `you` tag, in every repo. */
export function modulesWaiting(
  groups: { modules: { tag: Pick<Tag, "kind"> }[] }[],
): number {
  return groups.reduce(
    (n, g) => n + g.modules.filter((m) => m.tag.kind === "you").length,
    0,
  );
}

type Module = components["schemas"]["ModuleOut"];
type Kind = NonNullable<Module["kind"]>;
/** The two kinds, as the choices of a select. */
export const KINDS: { value: string; label: string }[] = [
  { value: "service", label: "service" },
  { value: "library", label: "library" },
];

/** The choices of a module's Kind in its Edit form, and the one chosen at open. "as the
 * scan says" only when the scan gave a kind; "not known yet" only when there is no kind at
 * all, so a rename does not set one. */
export function kindChoice(
  module: Pick<Module, "kind" | "kind_source" | "scan_kind">,
): { options: { value: string; label: string }[]; selected: string } {
  const { kind, kind_source, scan_kind } = module;
  if (kind === null && scan_kind === null)
    return {
      options: [{ value: "", label: "not known yet" }, ...KINDS],
      selected: "",
    };
  const options = scan_kind
    ? [...KINDS, { value: "scan", label: `as the scan says (${scan_kind})` }]
    : KINDS;
  return {
    options,
    selected: kind_source === "scan" && scan_kind ? "scan" : (kind ?? ""),
  };
}

/** The kind that Save sends for a choice of `kindChoice`: null takes the scan's kind, or
 * keeps a kind not known yet. */
export function kindSent(value: string): Kind | null {
  return value === "service" || value === "library" ? value : null;
}

type Api = ReturnType<typeof createApi>;

/** `POST /systems/{id}/confirm`: the person's act that confirms a planned system. */
export function confirmSystem(api: Api, id: string) {
  return api.POST("/systems/{system_id}/confirm", {
    params: { path: { system_id: id } },
  });
}

/** `PUT /modules/{id}/repo`: the person's act that gives a planned module its repo. */
export function giveRepo(api: Api, moduleId: string, repoId: string) {
  return api.PUT("/modules/{module_id}/repo", {
    params: { path: { module_id: moduleId } },
    body: { repo_id: repoId },
  });
}

/** True while the page must read the placement again: it is not known yet (the first read
 * failed or runs) or the state is `waiting`. */
export function placementPolls(
  p: components["schemas"]["PlacementOut"] | null,
): boolean {
  return p === null || p.state === "waiting";
}
