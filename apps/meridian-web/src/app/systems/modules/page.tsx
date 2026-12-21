"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import type { components } from "@/lib/generated/api";
import { createApi, errorDetail } from "@/lib/generated/client";
import {
  goesInto,
  KINDS,
  kindChoice,
  kindSent,
  modulesWaiting,
  repoChoices,
} from "@/lib/systems";
import { Ask } from "../Ask";
import { SystemForm } from "../SystemForm";
import { useViewCounts, Views } from "../Views";
import { type Act, ModuleTable, type ModuleView } from "./ModuleTable";

type Group = components["schemas"]["RepoModulesOut"];

/** What is open in the page: one box at a time; while it is open, every opener is off. */
type Box =
  | { kind: "add" }
  | {
      kind: "give_repo";
      view: ModuleView;
      repos: { id: string; name: string }[];
    }
  | { kind: "confirm" | "edit" | "retire"; view: ModuleView }
  | { kind: "link"; view: ModuleView; group: Group };

/** The Modules view of Systems: the modules of each repo, with their kinds, systems and
 * states. The API gives each tag, reason and act; the page runs the act a person picks. */
export default function ModulesPage() {
  const [written, setWritten] = useState(0);
  const counts = useViewCounts(written);
  const [groups, setGroups] = useState<Group[] | null>(null);
  const [error, setError] = useState("");
  const [readError, setReadError] = useState("");
  const [box, setBox] = useState<Box | null>(null);
  const [busy, setBusy] = useState(false);
  const [boxError, setBoxError] = useState("");
  const opener = useRef<HTMLElement | null>(null);
  const refocus = useRef(false);
  const addModule = useRef<HTMLButtonElement>(null);
  const linkTo = useRef<HTMLSelectElement>(null);

  async function read() {
    try {
      const { data, error: apiError } = await createApi().GET("/modules");
      if (data) {
        setGroups(data);
        setReadError("");
      } else setReadError(errorDetail(apiError));
    } catch (e) {
      setReadError(String(e));
    }
  }
  // biome-ignore lint/correctness/useExhaustiveDependencies: read once, when the page opens
  useEffect(() => {
    read();
  }, []);
  // The system page links to `#module-<id>`: the row is there only after the first read.
  const loaded = groups !== null;
  useEffect(() => {
    if (loaded && location.hash)
      document.getElementById(location.hash.slice(1))?.scrollIntoView();
  }, [loaded]);

  /** Open a box; `from` is the button that opened it (Safari does not focus a clicked
   * button, so the active element cannot tell). */
  function open(b: Box, from: HTMLElement) {
    opener.current = from;
    setBoxError("");
    setBox(b);
  }

  /** Close the box; the focus goes back to its opener once the opener is on again. */
  function close() {
    setBox(null);
    setBoxError("");
    refocus.current = true;
  }
  // After a change the opener is on only when `busy` ends too, in a later render than a
  // timer could wait for; so the focus moves in the render where both have ended. An act
  // that took the opener's row or button away sends the focus to "Add a module".
  useEffect(() => {
    if (refocus.current && box === null && !busy) {
      refocus.current = false;
      (opener.current?.isConnected
        ? opener.current
        : addModule.current
      )?.focus();
    }
  }, [box, busy]);

  /** Run one change; on success close the box and read the modules again. */
  async function act(
    call: () => Promise<{ error?: unknown; response: Response }>,
  ) {
    setBusy(true);
    setBoxError("");
    setError("");
    try {
      const { error: apiError, response } = await call();
      if (response.ok) {
        close();
        await read();
        setWritten((n) => n + 1); // the view counts read again
      } else (box ? setBoxError : setError)(errorDetail(apiError));
    } catch (e) {
      (box ? setBoxError : setError)(String(e));
    } finally {
      setBusy(false);
    }
  }

  const path = (v: ModuleView) => ({
    params: { path: { module_id: v.module.id } },
  });

  function onAct(a: Act, view: ModuleView, from: HTMLElement) {
    if (a === "ignore") {
      opener.current = from;
      refocus.current = true;
      act(() => createApi().POST("/modules/{module_id}/ignore", path(view)));
      return;
    }
    if (a === "give_repo") {
      // the list of repos is read when the form opens (GET /repos runs Git: not on each view)
      setError("");
      createApi()
        .GET("/repos")
        .then(({ data, error: apiError }) => {
          if (data) open({ kind: a, view, repos: data.repos }, from);
          else setError(errorDetail(apiError));
        })
        .catch((e: unknown) => setError(String(e)));
      return;
    }
    if (a !== "link") return open({ kind: a, view }, from);
    const group = groups?.find((g) => g.repo?.id === view.module.repo_id);
    if (group) open({ kind: a, view, group }, from);
  }

  if (!groups)
    return (
      <main>
        {readError ? (
          <p role="alert">{readError}</p>
        ) : (
          <p className="lead">Reading the modules…</p>
        )}
      </main>
    );

  const waiting = modulesWaiting(groups);
  const off = busy || box !== null;
  const noRepo = groups.length === 0;
  const empty = groups.every((g) => g.modules.length === 0);
  const targets =
    box?.kind === "link"
      ? box.group.modules.filter((v) => v.module.state === "proposed")
      : [];

  return (
    <main>
      <div className="head">
        <h1>Systems</h1>
        {waiting > 0 && (
          <div className="act">
            <span className="tag you">
              {waiting === 1
                ? "1 module waits on you"
                : `${waiting} modules wait on you`}
            </span>
          </div>
        )}
      </div>
      <Views current="modules" counts={counts} />
      <p className="lead">
        A module is a part of one repo. It is a service when other deployed
        software can call it, and a library when not. The scan finds modules;
        you confirm them.
      </p>
      {readError && <p role="alert">{readError}</p>}
      {error && <p role="alert">{error}</p>}

      {empty ? (
        <p className="lead">
          No modules yet. Add a repo and scan it, or add a module by hand.
        </p>
      ) : (
        <ModuleTable groups={groups} busy={off} onAct={onAct} />
      )}

      {box?.kind === "confirm" && (
        <SystemForm
          title={`Confirm ${box.view.module.name}`}
          fields={[
            {
              name: "name",
              label: "Name",
              value: box.view.module.name,
              required: true,
            },
          ]}
          submit="Confirm"
          busy={busy}
          error={boxError}
          onSubmit={(v) =>
            act(() =>
              createApi().POST("/modules/{module_id}/confirm", {
                ...path(box.view),
                body: { name: v.name },
              }),
            )
          }
          onCancel={close}
        >
          {goesInto(box.view) && (
            <div>
              <p className="hint">{goesInto(box.view)}</p>
            </div>
          )}
        </SystemForm>
      )}
      {box?.kind === "give_repo" && (
        <SystemForm
          title={`Give ${box.view.module.name} its repo`}
          fields={[
            {
              name: "repo_id",
              label: "Repo",
              value:
                repoChoices(box.repos, box.view.module.planned_repo)[0]
                  ?.value ?? "",
              options: repoChoices(box.repos, box.view.module.planned_repo),
            },
          ]}
          submit="Give the repo"
          busy={busy || box.repos.length === 0}
          error={boxError}
          onSubmit={(v) =>
            act(() =>
              createApi().PUT("/modules/{module_id}/repo", {
                ...path(box.view),
                body: { repo_id: v.repo_id },
              }),
            )
          }
          onCancel={close}
        >
          <div>
            <p className="hint">
              No repo for it yet? Add it in the{" "}
              <Link href="/systems/repos">Repos view</Link>, then come back.
            </p>
          </div>
        </SystemForm>
      )}
      {box?.kind === "edit" && (
        <SystemForm
          title={`Edit ${box.view.module.name}`}
          fields={[
            {
              name: "name",
              label: "Name",
              value: box.view.module.name,
              required: true,
            },
            {
              name: "kind",
              label: "Kind",
              value: kindChoice(box.view.module).selected,
              options: kindChoice(box.view.module).options,
            },
          ]}
          submit="Save"
          busy={busy}
          error={boxError}
          onSubmit={(v) =>
            act(() =>
              createApi().PUT("/modules/{module_id}", {
                ...path(box.view),
                body: {
                  name: v.name,
                  kind: kindSent(v.kind),
                },
              }),
            )
          }
          onCancel={close}
        />
      )}
      {box?.kind === "link" && (
        <Ask
          title={`Link ${box.view.module.name} to a module that the scan found`}
          act="Link"
          busy={busy || targets.length === 0}
          error={boxError}
          onAct={() => {
            const to = linkTo.current?.value;
            if (to)
              act(() =>
                createApi().POST("/modules/{module_id}/link", {
                  ...path(box.view),
                  body: { to },
                }),
              );
          }}
          onCancel={close}
        >
          {targets.length === 0 ? (
            <p>The last scan proposes no module in {box.group.repo?.name}.</p>
          ) : (
            <p>
              <label className="row-label" htmlFor="link-to">
                Module
              </label>{" "}
              <select id="link-to" ref={linkTo}>
                {targets.map((t) => (
                  <option key={t.module.id} value={t.module.id}>
                    {t.module.name}
                  </option>
                ))}
              </select>
            </p>
          )}
        </Ask>
      )}
      {box?.kind === "retire" && (
        <Ask
          title={`Retire ${box.view.module.name}?`}
          act="Retire"
          busy={busy}
          error={boxError}
          onAct={() =>
            act(() =>
              createApi().POST("/modules/{module_id}/retire", path(box.view)),
            )
          }
          onCancel={close}
        >
          <p>It leaves every system. Its decisions stay readable.</p>
        </Ask>
      )}
      {box?.kind === "add" && (
        <SystemForm
          title="Add a module"
          fields={[
            {
              name: "repo_id",
              label: "Repo",
              value: groups[0]?.repo?.id ?? "",
              options: groups.flatMap((g) =>
                g.repo ? [{ value: g.repo.id, label: g.repo.name }] : [],
              ),
            },
            { name: "name", label: "Name", value: "", required: true },
            {
              name: "path",
              label: "Path",
              value: "",
              hint: "The folder of the module in the repo. Leave it empty when the repo is the module.",
            },
            { name: "kind", label: "Kind", value: "service", options: KINDS },
          ]}
          submit="Add the module"
          busy={busy}
          error={boxError}
          onSubmit={(v) =>
            act(() =>
              createApi().POST("/modules", {
                body: {
                  repo_id: v.repo_id,
                  name: v.name,
                  path: v.path,
                  kind: v.kind as "service" | "library",
                },
              }),
            )
          }
          onCancel={close}
        />
      )}
      <p>
        {/* stays mounted while its form is open, so Cancel can give the focus back */}
        <button
          type="button"
          ref={addModule}
          hidden={box?.kind === "add"}
          disabled={off || noRepo}
          aria-describedby={noRepo ? "add-why" : undefined}
          onClick={(e) => open({ kind: "add" }, e.currentTarget)}
        >
          Add a module
        </button>
        {noRepo && (
          <>
            {" "}
            <span className="sys-meta" id="add-why">
              Add a repo first.
            </span>
          </>
        )}
      </p>
    </main>
  );
}
