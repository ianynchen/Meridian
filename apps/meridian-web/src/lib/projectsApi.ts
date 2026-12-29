import type { components } from "./generated/api";
import { createApi } from "./generated/client";
import { read } from "./promptsApi";

/** The choice "New system…" of the form: no id of a system. */
export const NEW_SYSTEM = "new";

/** All projects with their progress. */
export const readProjects = (fetchImpl?: typeof fetch) =>
  read(createApi(fetchImpl).GET("/projects"));

/** The systems that the form offers. */
export const readSystems = (fetchImpl?: typeof fetch) =>
  read(createApi(fetchImpl).GET("/systems"));

/** The request of the "New project" form. It has one choice only for the system. */
export function newProject(
  form: FormData,
): components["schemas"]["NewDocumentIn"] {
  const text = (name: string) => String(form.get(name) ?? "");
  const system = text("system");
  return {
    title: text("title"),
    prefix: text("prefix"),
    brief_problem: text("brief_problem"),
    brief_proposal: text("brief_proposal"),
    sources: [], // shortcut: the form has no source or skip field yet (research.md §16)
    ...(system === NEW_SYSTEM
      ? { new_system: text("new_system").trim() }
      : system && { system_id: system }),
  };
}

/** Whether the server refused the name of the new system.
 * shortcut: the answer names no field, so this reads its words; use a field when it has one. */
export const systemRefusal = (system: string, detail: string) =>
  system === NEW_SYSTEM && detail.startsWith("A system ");
