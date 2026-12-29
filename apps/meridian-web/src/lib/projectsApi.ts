import type { components } from "./generated/api";
import { createApi } from "./generated/client";
import { read, send } from "./promptsApi";

/** The choice "New system…" of the form: no id of a system. */
export const NEW_SYSTEM = "new";

/** All projects with their progress. */
export const readProjects = (fetchImpl?: typeof fetch) =>
  read(createApi(fetchImpl).GET("/projects"));

/** One project with its progress. */
export const readProject = (id: string, fetchImpl?: typeof fetch) =>
  read(
    createApi(fetchImpl).GET("/projects/{project_id}", {
      params: { path: { project_id: id } },
    }),
  );

/** Every document, of all projects. */
export const readDocuments = (fetchImpl?: typeof fetch) =>
  read(createApi(fetchImpl).GET("/documents"));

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

const project = (id: string) => ({ params: { path: { project_id: id } } });

/** Choose the system of a project; "" is "Not known yet". Gives the reason of a refusal, "" when
 * it is done, as each act below. */
export const chooseSystem = (
  id: string,
  system: string,
  fetchImpl?: typeof fetch,
) =>
  send(
    createApi(fetchImpl).PUT("/projects/{project_id}/system", {
      ...project(id),
      body: { system_id: system || null },
    }),
  );

export const addNeed = (id: string, needs: string, fetchImpl?: typeof fetch) =>
  send(
    createApi(fetchImpl).POST("/projects/{project_id}/needs", {
      ...project(id),
      body: { project_id: needs },
    }),
  );

export const removeNeed = (
  id: string,
  needs: string,
  fetchImpl?: typeof fetch,
) =>
  send(
    createApi(fetchImpl).DELETE("/projects/{project_id}/needs/{needs_id}", {
      params: { path: { project_id: id, needs_id: needs } },
    }),
  );

export type Mark = components["schemas"]["MarkIn"]["mark"];

export const markProject = (id: string, mark: Mark, fetchImpl?: typeof fetch) =>
  send(
    createApi(fetchImpl).POST("/projects/{project_id}/mark", {
      ...project(id),
      body: { mark },
    }),
  );

export const reopenProject = (id: string, fetchImpl?: typeof fetch) =>
  send(createApi(fetchImpl).POST("/projects/{project_id}/reopen", project(id)));
