"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import type { components } from "@/lib/generated/api";
import { createApi, errorDetail } from "@/lib/generated/client";
import { STATE } from "@/lib/progress";
import { linkText } from "@/lib/systems";
import { Tag } from "../../projects/parts";
import { Ask } from "../Ask";
import { SystemForm } from "../SystemForm";
import { type Member, Members } from "./Members";

type Detail = components["schemas"]["SystemDetailOut"];

/** What is open in the page: one box at a time; while it is open, every opener is off. */
type Box =
  | { kind: "add" | "edit" | "delete" }
  | { kind: "remove"; member: Member };

/** One system: its name, issues link, Edit and Delete, the form that adds confirmed
 * modules, its projects and its modules. The API gives the modules that can be added. */
export default function SystemPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const [detail, setDetail] = useState<Detail | null>(null);
  const [readError, setReadError] = useState("");
  const [box, setBox] = useState<Box | null>(null);
  const [chosen, setChosen] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [boxError, setBoxError] = useState("");
  const opener = useRef<HTMLElement | null>(null);
  const refocus = useRef(false);
  const addModules = useRef<HTMLButtonElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const path = { params: { path: { system_id: id } } };

  async function read() {
    try {
      const { data, error: apiError } = await createApi().GET(
        "/systems/{system_id}",
        path,
      );
      if (data) {
        setDetail(data);
        setReadError("");
      } else setReadError(errorDetail(apiError));
    } catch (e) {
      setReadError(String(e));
    }
  }
  // biome-ignore lint/correctness/useExhaustiveDependencies: read again only when the id changes
  useEffect(() => {
    read();
  }, [id]);

  /** Open a box; `from` is the button that opened it (Safari does not focus a clicked
   * button, so the active element cannot tell). */
  function open(b: Box, from: HTMLElement) {
    opener.current = from;
    setBoxError("");
    setChosen([]);
    setBox(b);
  }

  /** Close the box; the focus goes back to its opener once the opener is on again. */
  function close() {
    setBox(null);
    setBoxError("");
    refocus.current = true;
  }
  // After a change the opener is on only when `busy` ends too, in a later render than a
  // timer could wait for; so the focus moves in the render where both have ended. A Remove
  // takes its row away: the focus goes to "Add modules"; when that is off (every module
  // added), to the heading.
  useEffect(() => {
    if (refocus.current && box === null && !busy) {
      refocus.current = false;
      const to = opener.current?.isConnected
        ? opener.current
        : addModules.current;
      (to && !(to as HTMLButtonElement).disabled
        ? to
        : heading.current
      )?.focus();
    }
  }, [box, busy]);

  /** Run one change; on success run `after` (by default: close the box and read the
   * system again), else show the refusal in the box. */
  async function act(
    call: () => Promise<{ error?: unknown; response: Response }>,
    after: () => unknown = async () => {
      close();
      await read();
    },
  ) {
    setBusy(true);
    setBoxError("");
    try {
      const { error: apiError, response } = await call();
      if (response.ok) await after();
      else setBoxError(errorDetail(apiError));
    } catch (e) {
      setBoxError(String(e));
    } finally {
      setBusy(false);
    }
  }

  const crumb = (
    <p className="crumb">
      <Link href="/systems">Systems</Link>
    </p>
  );
  if (!detail)
    return (
      <main>
        {crumb}
        {readError ? (
          <p role="alert">{readError}</p>
        ) : (
          <p className="lead">Reading the system…</p>
        )}
      </main>
    );

  const { system, members, projects, addable, add_why } = detail;
  const off = busy || box !== null;

  return (
    <main>
      {crumb}
      <div className="head">
        <h1 ref={heading} tabIndex={-1}>
          {system.name}
          {system.state === "planned" && (
            <>
              {" "}
              <span className="sys-meta">planned</span>
            </>
          )}
        </h1>
        <div className="act">
          {add_why && (
            <span className="sys-meta" id="add-why">
              {add_why}
            </span>
          )}
          <button
            type="button"
            className="solid"
            ref={addModules}
            disabled={off || addable.length === 0}
            aria-describedby={add_why ? "add-why" : undefined}
            onClick={(e) => open({ kind: "add" }, e.currentTarget)}
          >
            Add modules
          </button>
        </div>
      </div>
      <div className="facts">
        <span>
          <strong>Issues</strong>{" "}
          {system.issues_url ? (
            <a href={system.issues_url}>{linkText(system.issues_url)}</a>
          ) : (
            "none"
          )}
        </span>
        <span>
          <button
            type="button"
            className="small"
            disabled={off}
            onClick={(e) => open({ kind: "edit" }, e.currentTarget)}
          >
            Edit
          </button>
          <button
            type="button"
            className="small"
            disabled={off}
            onClick={(e) => open({ kind: "delete" }, e.currentTarget)}
          >
            Delete
          </button>
        </span>
      </div>

      {box?.kind === "add" && (
        <SystemForm
          title={`Add modules to ${system.name}`}
          fields={[]}
          submit={`Add ${chosen.length} ${chosen.length === 1 ? "module" : "modules"}`}
          busy={busy || chosen.length === 0}
          error={boxError}
          onSubmit={() =>
            act(() =>
              createApi().POST("/systems/{system_id}/modules", {
                ...path,
                body: { module_ids: chosen },
              }),
            )
          }
          onCancel={close}
        >
          <div>
            <span className="row-label" id="add-h">
              Modules
            </span>
            <div>
              <fieldset
                className="opts"
                aria-labelledby="add-h"
                aria-describedby="add-hint"
              >
                {addable.map((a) => (
                  <label key={a.module.id}>
                    <input
                      type="checkbox"
                      checked={chosen.includes(a.module.id)}
                      onChange={(e) =>
                        setChosen((c) =>
                          e.target.checked
                            ? [...c, a.module.id]
                            : c.filter((x) => x !== a.module.id),
                        )
                      }
                    />
                    {a.module.name} <span className="id">{a.repo.name}</span>
                  </label>
                ))}
              </fieldset>
              <p className="hint" id="add-hint">
                Only confirmed modules that are not in {system.name}. A module
                can be in more than one system.
              </p>
            </div>
          </div>
        </SystemForm>
      )}
      {box?.kind === "edit" && (
        <SystemForm
          title="Edit the system"
          fields={[
            { name: "name", label: "Name", value: system.name, required: true },
            {
              name: "issues_url",
              label: "Issues link",
              value: system.issues_url ?? "",
              hint: "Where the work orders of its modules go.",
            },
          ]}
          submit="Save"
          busy={busy}
          error={boxError}
          onSubmit={(v) =>
            act(() =>
              createApi().PUT("/systems/{system_id}", {
                ...path,
                body: { name: v.name, issues_url: v.issues_url || null },
              }),
            )
          }
          onCancel={close}
        />
      )}
      {box?.kind === "delete" && (
        <Ask
          title={`Delete ${system.name}?`}
          act="Delete"
          busy={busy}
          error={boxError}
          onAct={() =>
            act(
              () => createApi().DELETE("/systems/{system_id}", path),
              () => router.push("/systems"),
            )
          }
          onCancel={close}
        >
          <p>Its modules stay in Systems.</p>
        </Ask>
      )}
      {box?.kind === "remove" && (
        <Ask
          title={`Remove ${box.member.module.name} from ${system.name}?`}
          act="Remove"
          busy={busy}
          error={boxError}
          onAct={() =>
            act(() =>
              createApi().DELETE("/systems/{system_id}/modules/{module_id}", {
                params: {
                  path: { system_id: id, module_id: box.member.module.id },
                },
              }),
            )
          }
          onCancel={close}
        />
      )}
      {readError && <p role="alert">{readError}</p>}

      <section aria-labelledby="projects-h">
        <h2 id="projects-h">Projects</h2>
        {projects.length === 0 ? (
          <p className="lead">No project is for this system yet.</p>
        ) : (
          <ul className="projects">
            {projects.map((p) => (
              <li key={p.id} className="quiet">
                <div className="top">
                  <Link href={`/projects/${p.id}`}>{p.title}</Link>
                  <Tag kind={STATE[p.state].kind}>{STATE[p.state].text}</Tag>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section aria-labelledby="modules-h">
        <h2 id="modules-h">Modules</h2>
        {members.length === 0 ? (
          <p className="lead">No modules yet.</p>
        ) : (
          <Members
            members={members}
            busy={off}
            onRemove={(member, from) => open({ kind: "remove", member }, from)}
          />
        )}
      </section>
    </main>
  );
}
