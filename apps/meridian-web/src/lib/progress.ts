import type { components } from "./generated/api";
import { workOrderHref } from "./workOrder";

export type ProjectsAnswer = components["schemas"]["ProjectsOut"];
export type ProjectProgress = components["schemas"]["ProjectOut"];
export type Place = components["schemas"]["PlaceOut"];
type ComponentsOut = components["schemas"]["ComponentsOut"];
type Counts = ProjectsAnswer["counts"];
type State = ProjectProgress["state"];

/** The projects that a filter button shows: those that wait on the owner, or ready to start. */
export type Filter = "waits" | "ready";

/** A text of a project with the page it is about. */
type Target = { text: string; href: string | null };

/** The state of a project as a tag: its colour and its words. */
export const STATE: Record<
  State,
  { kind: "ok" | "work" | "none"; text: string }
> = {
  in_progress: { kind: "work", text: "in progress" },
  not_started: { kind: "none", text: "not started" },
  done: { kind: "ok", text: "done" },
  stopped: { kind: "none", text: "stopped" },
};

/** The projects by system, in the order of the API: it has sorted them. */
export function groups(
  projects: ProjectProgress[],
): { name: string; href: string | null; projects: ProjectProgress[] }[] {
  const bySystem = new Map<string | null, ProjectProgress[]>();
  for (const p of projects)
    bySystem.set(p.system.id, [...(bySystem.get(p.system.id) ?? []), p]);
  return [...bySystem].map(([id, list]) => ({
    name: list[0].system.name ?? "System not known yet",
    href: id && `/systems/${id}`,
    projects: list,
  }));
}

/** The page of a place of the project: its work order, its document, or the Plans page. */
export function hrefOf(projectId: string, place: Place): string | null {
  if (place.work_order && place.tdd_id)
    return workOrderHref(projectId, place.tdd_id, place.work_order);
  if (place.document_id) return `/documents/${place.document_id}`;
  return place.tdd_id ? plansHref(projectId) : null;
}

export const plansHref = (projectId: string) => `/projects/${projectId}/plans`;

/** "5 projects: 1 done, 3 in progress, 1 not started.", with no part that is 0. */
export function lead(counts: Counts): string {
  const states = ["done", "in_progress", "not_started", "stopped"] as const;
  const total = states.reduce((n, s) => n + counts[s], 0);
  const parts = states
    .filter((s) => counts[s] > 0)
    .map((s) => `${counts[s]} ${STATE[s].text}`);
  return `${total} ${total === 1 ? "project" : "projects"}: ${parts.join(", ")}.`;
}

export function filterText(filter: Filter, count: number): string {
  if (filter === "waits")
    return `${count} ${count === 1 ? "waits" : "wait"} on you`;
  return `${count} ${count === 1 ? "is" : "are"} ready to start`;
}

export function shown(
  projects: ProjectProgress[],
  filter: Filter | null,
): ProjectProgress[] {
  if (filter === null) return projects;
  return projects.filter((p) =>
    filter === "waits" ? p.waiting > 0 : p.ready !== null,
  );
}

/** "4 of 7 work orders done". */
const ordersDone = (p: ProjectProgress) =>
  `${p.orders_done} of ${p.orders} work ${p.orders === 1 ? "order" : "orders"} done`;

/** The API gives the state tag of a work order; these are the tags that need other words in a
 * sentence. */
const IN_A_SENTENCE: Record<string, string> = {
  coding: "in coding",
  review: "in review",
  fixing: "in a fix round",
  gate: "at the gate",
  "PR review": "in PR review",
  "Checking the decisions": "checking the decisions",
  "Writing the review brief": "writing the review brief",
};

/** Where a project in progress is: the stages, then its work orders at work or for the owner. */
export function where(p: ProjectProgress): {
  stages: Target[];
  orders: (Target & { id: string })[];
} {
  return {
    stages: p.where
      .filter((w) => !w.work_order)
      .map((w) => ({
        text: w.kind === "count" ? ordersDone(p) : w.text,
        href: hrefOf(p.id, w),
      })),
    orders: p.where.flatMap((w) => {
      if (!w.work_order) return [];
      const tag = w.tag ?? "";
      return {
        id: w.work_order,
        text: `${IN_A_SENTENCE[tag] ?? tag}${w.repo ? `, repo ${w.repo}` : ""}`,
        href: hrefOf(p.id, w),
      };
    }),
  };
}

/** What waits on the owner at `places`: "2 items wait on you", or the pull requests when only they
 * wait; "" when nothing waits. */
export function waitsText(places: Place[]): string {
  const n = places.reduce((sum, w) => sum + w.count, 0);
  if (n === 0) return "";
  if (places.every((w) => w.tag === "passes"))
    return n === 1
      ? "1 pull request is ready to merge"
      : `${n} pull requests are ready to merge`;
  return `${n} ${n === 1 ? "item waits" : "items wait"} on you`;
}

/** "Next: start wave 1", or the reason why the next wave cannot start; with the page where the
 * owner acts. A step on the work queue or on a work order is taken on the Plans page: a work
 * order with no run has no page. */
export function nextStep(p: ProjectProgress): Target | null {
  if (!p.ready) return null;
  const { text, tdd_id, kind } = p.ready;
  return {
    text:
      kind === "step" ? `Next: ${text[0].toLowerCase()}${text.slice(1)}` : text,
    href: tdd_id ? plansHref(p.id) : hrefOf(p.id, p.ready),
  };
}

/** The one line of a project that is not in progress. */
export function closedText(p: ProjectProgress): string {
  if (p.state === "not_started") return "The PRD has no text yet";
  if (!p.mark) return ordersDone(p);
  const by = p.mark.by.startsWith("human:") ? "you" : p.mark.by;
  const on = new Date(p.mark.at).toLocaleDateString("en-GB", {
    day: "numeric",
    month: "long",
  });
  const what = p.mark.kind === "done" ? "Marked as done" : "Stopped";
  const at = p.orders > 0 ? `, at ${ordersDone(p).replace(/ done$/, "")}` : "";
  return `${what} by ${by} on ${on}${at}`;
}

/** The projects that `project` can get as a new dependency, as the choices of a select. */
export const needChoices = (all: ProjectProgress[], project: ProjectProgress) =>
  all
    .filter(
      (p) => p.id !== project.id && !project.needs.some((n) => n.id === p.id),
    )
    .map((p) => ({ value: p.id, label: p.title }));

/** The server's refusal. It gives a circle as the titles only: "A → B → A". */
export const refusalText = (detail: string) =>
  detail.includes(" → ") ? `This makes a circle: ${detail}` : detail;

/** The work orders done of a component (or of "integration"), as a tag. */
export function ordersOf(
  project: ProjectProgress,
  component: string,
): { kind: "ok" | "work" | "none"; text: string } {
  if (project.error) return { kind: "none", text: "not read" };
  const found = project.by_component.find((c) => c.id === component);
  if (!found) return { kind: "none", text: "not started" };
  const { state, done, orders } = found;
  return { kind: state, text: `${done} of ${orders} done` };
}

/** `waits`: whether what waits on the owner is known. A marked project waits for nobody. */
export type PlansOut = ComponentsOut & {
  waits: "known" | "nobody" | "not read";
};

/** `data` with the numbers of what waits from the project, so that the map agrees with the head of
 * the page, and a marked project has none. */
export function withWaits(
  data: ComponentsOut,
  project: ProjectProgress,
): PlansOut {
  const at = (...ids: (string | null)[]) =>
    project.waits
      .filter((w) => w.document_id && ids.includes(w.document_id))
      .reduce((sum, w) => sum + w.count, 0);
  const plan = data.integration_plan;
  return {
    ...data,
    waits: project.mark ? "nobody" : project.error ? "not read" : "known",
    components: data.components.map((c) => ({
      ...c,
      waiting: at(c.low_level_id, c.plan_id),
    })),
    integration_plan: plan && { ...plan, waiting_items: at(plan.id) },
  };
}
