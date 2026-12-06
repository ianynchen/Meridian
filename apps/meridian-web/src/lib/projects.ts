import type { components } from "./generated/api";

export type Summary = components["schemas"]["DocumentSummary"];

/** A project: a root PRD and every document under it, the PRD first. Owner decision
 * 2026-11-30: one project is one PRD tree, until Meridian has a project record. */
export type Project = { id: string; title: string; documents: Summary[] };

/** The projects of `documents`, in list order: one for each document with no parent. */
export function projects(documents: Summary[]): Project[] {
  const under = (id: string): Summary[] =>
    documents
      .filter((d) => d.parent_id === id)
      .flatMap((d) => [d, ...under(d.id)]);
  return documents
    .filter((d) => (d.parent_id ?? null) === null)
    .map((root) => ({
      id: root.id,
      title: root.title,
      documents: [root, ...under(root.id)],
    }));
}

/** The project that holds the document `id` (its root or any document under it). */
export function projectOf(
  documents: Summary[],
  id: string,
): Project | undefined {
  return projects(documents).find((p) => p.documents.some((d) => d.id === id));
}

type Detail = components["schemas"]["DocumentDetail"];
type ChildOut = components["schemas"]["ChildOut"];

/** A component of a TDD, with the low-level TDD that was started from it, if any. */
type Component = { id: string; name: string; child?: ChildOut };

/** The components of a TDD: the blocks of the section that its child documents start
 * from, in the document's order. [] for a document with no such section. */
export function componentsOf(tdd: Detail): Component[] {
  const section = tdd.sections.find((s) => s.id === tdd.child_item_section);
  return (section?.blocks ?? []).map((b) => ({
    id: b.label,
    name: typeof b.fields?.name === "string" ? b.fields.name : "",
    child: tdd.children.find((c) => c.item === b.label),
  }));
}

/** How far a stage is: done, in work, not started, or not built in Meridian yet. */
type StageState = "ok" | "work" | "none" | "nb";
export type Stage = { label: string; state: StageState; text: string };

/** The seven stages of a project, for its stage line. `total` is the number of components
 * of its TDD, or null while the page does not know it. */
export function stages(project: Project, total: number | null): Stage[] {
  const of = (type: string) =>
    project.documents.filter((d) => d.doc_type === type);
  const one = (label: string, type: string): Stage => {
    const docs = of(type);
    if (docs.length === 0) return { label, state: "none", text: "not started" };
    const ratified = docs.filter((d) => d.state === "ratified").length;
    if (docs.length === 1)
      return {
        label,
        state: ratified ? "ok" : "work",
        text: docs[0].state,
      };
    return {
      label,
      state: ratified === docs.length ? "ok" : "work",
      text: `${ratified} of ${docs.length} ratified`,
    };
  };
  const low = of("low-level-tdd");
  const ratified = low.filter((d) => d.state === "ratified").length;
  const lowLevel: Stage =
    low.length === 0
      ? { label: "Low-level TDDs", state: "none", text: "not started" }
      : {
          label: "Low-level TDDs",
          state:
            total === low.length && ratified === low.length ? "ok" : "work",
          text:
            total === null
              ? `${low.length} started, ${ratified} ratified`
              : `${low.length} of ${total}, ${ratified} ratified`,
        };
  return [
    { label: "Brief", state: "ok", text: "done" },
    one("PRD", "prd"),
    one("FRD", "frd"),
    one("TDD", "tdd"),
    lowLevel,
    // shortcut: reads the first TDD's integration plan only; count one per TDD when a
    // project with several TDDs is real
    plansStage(of("plan"), low, total, of("integration-plan")[0]),
    // A plan holds its work orders; the build of a work order is not in Meridian yet.
    { label: "Work orders", state: "nb", text: "not built" },
  ];
}

/** The steps after the TDD (low-level TDDs, plans, work orders), each with the documents
 * it counts, for the project page's step line. The same stages as the projects list. */
export function laterStages(
  project: Project,
  total: number | null,
): (Stage & { docs: Summary[] })[] {
  const of = (type: string) =>
    project.documents.filter((d) => d.doc_type === type);
  const counted: Record<string, Summary[]> = {
    "Low-level TDDs": of("low-level-tdd"),
    Plans: [...of("plan"), ...of("integration-plan")],
  };
  return stages(project, total)
    .slice(4)
    .map((s) => ({ ...s, docs: counted[s.label] ?? [] }));
}

/** The number of components of the TDDs, or null until each TDD is read. */
export function componentCount(
  tdds: Summary[],
  details: Record<string, Detail>,
): number | null {
  if (tdds.length === 0 || tdds.some((t) => !details[t.id])) return null;
  return tdds.reduce((n, t) => n + componentsOf(details[t.id]).length, 0);
}

/** The stage of the plans: one plan for each low-level TDD, and the integration plan. Done
 * only when each component of the TDD has a low-level TDD with a ratified plan, and the
 * integration plan is ratified. */
function plansStage(
  plans: Summary[],
  low: Summary[],
  total: number | null,
  integration: Summary | undefined,
): Stage {
  if (plans.length === 0)
    return { label: "Plans", state: "none", text: "not started" };
  const ratified = plans.filter((d) => d.state === "ratified").length;
  const all = total === low.length && ratified === low.length;
  const text = `${plans.length} of ${low.length}, ${ratified} ratified`;
  if (all && integration?.state !== "ratified")
    return {
      label: "Plans",
      state: "work",
      text: `${text}; integration plan ${integration?.state ?? "not written"}`,
    };
  return { label: "Plans", state: all ? "ok" : "work", text };
}

/** The plan that was started from the low-level TDD `lowLevelId`, if any. */
export function planOf(
  project: Project,
  lowLevelId: string,
): Summary | undefined {
  return project.documents.find(
    (d) => d.doc_type === "plan" && d.parent_id === lowLevelId,
  );
}
