import Link from "next/link";
import { Fragment } from "react";
import { needChoices, type ProjectProgress } from "@/lib/progress";
import {
  addNeed,
  chooseSystem,
  type Mark,
  markProject,
  readProjects,
  readSystems,
  removeNeed,
  reopenProject,
} from "@/lib/projectsApi";
import { SystemForm } from "../../systems/SystemForm";
import { MarkAsk, StateRow } from "./ProjectMark";
import { type Found, useProjectActs } from "./useProjectActs";

type Choice = { value: string; label: string };
/** The choices are those of the press: a later read of the page does not change them. */
type Box =
  | { kind: "mark"; mark: Mark }
  | { kind: "system"; value: string; choices: Choice[] }
  | { kind: "need"; choices: Choice[] };

async function systemBox(project: ProjectProgress): Promise<Found<Box>> {
  const { data, error } = await readSystems();
  if (!data) return { error: `The systems could not be read: ${error}` };
  if (data.length === 0)
    return { note: "No system exists yet. Add one on the page Systems." };
  const choices = data.map(({ system }) => ({
    value: system.id,
    label: system.name,
  }));
  return {
    box: {
      kind: "system",
      value: project.system.id ?? "",
      choices: [{ value: "", label: "Not known yet" }, ...choices],
    },
  };
}

async function needBox(project: ProjectProgress): Promise<Found<Box>> {
  const { data, error } = await readProjects();
  if (!data) return { error: `The projects could not be read: ${error}` };
  const choices = needChoices(data.projects, project);
  if (choices.length > 0) return { box: { kind: "need", choices } };
  return {
    note:
      project.needs.length === 0
        ? "No other project exists."
        : "This project depends on each other project already.",
  };
}

/** The system of the project, and who gave it. */
export function SystemValue({
  system,
  tddId,
}: {
  system: ProjectProgress["system"];
  tddId?: string;
}) {
  const tdd = tddId ? (
    <Link href={`/documents/${tddId}`}>the TDD</Link>
  ) : (
    "the TDD"
  );
  const missing = system.missing && (
    <>
      ; {tdd} names {system.missing}, which is not in Systems
    </>
  );
  if (!system.id) return <p>Not known yet{missing}</p>;
  return (
    <p>
      <Link href={`/systems/${system.id}`}>{system.name}</Link>
      {system.source === "tdd" ? (
        <>; {tdd} names this system</>
      ) : (
        <> chosen by you{missing || "; the TDD confirms it"}</>
      )}
    </p>
  );
}

/** The note after "Open again". */
export const reopened = (paused: boolean) =>
  paused
    ? "The project is open again. Its development stays paused until you press “Resume development” on the Plans page."
    : "The project is open again.";

/** What a person decides about a project: its state, its system and the projects it needs; and the
 * projects that need it. Each act has its button at the right; its box opens under the rows. */
export function ProjectFacts({
  project,
  tddId,
  refresh,
}: {
  project: ProjectProgress;
  tddId?: string;
  refresh: () => Promise<void>;
}) {
  const { area, box, busy, error, note, open, close, act } =
    useProjectActs<Box>(refresh);
  const { id, system, needs, needed_by } = project;
  const off = busy || box !== null;
  const common = { busy, error, onCancel: close };
  const add = (
    <button
      type="button"
      disabled={off}
      onClick={(e) => open(e.currentTarget, () => needBox(project))}
    >
      Add<span className="sr-only"> a project that this one needs</span>
    </button>
  );
  return (
    <section
      ref={area}
      aria-label="State, system and dependencies"
      onKeyDown={(e) => {
        if (e.key === "Escape" && box) close();
      }}
    >
      <dl className="standing">
        <StateRow
          project={project}
          off={off}
          onAsk={(mark, button) =>
            open(button, async () => ({ box: { kind: "mark", mark } }))
          }
          onReopen={(button) =>
            act(() => reopenProject(id), button, reopened(project.paused))
          }
        />
        <div>
          <dt>System</dt>
          <dd>
            <SystemValue system={system} tddId={tddId} />
          </dd>
          <dd>
            {system.source !== "tdd" && (
              <button
                type="button"
                disabled={off}
                onClick={(e) => open(e.currentTarget, () => systemBox(project))}
              >
                {system.id ? "Change" : "Choose"}
                <span className="sr-only"> the system</span>
              </button>
            )}
          </dd>
        </div>
        <div>
          <dt>Depends on</dt>
          {needs.length === 0 && (
            <>
              <dd>
                <span>No other project</span>
              </dd>
              <dd>{add}</dd>
            </>
          )}
          {needs.map((n, i) => (
            <Fragment key={n.id}>
              <dd>
                <Link href={`/projects/${n.id}`}>{n.title}</Link>
                <span>{n.not_complete ?? "done"}</span>
              </dd>
              <dd>
                <button
                  type="button"
                  disabled={off}
                  onClick={(e) =>
                    act(() => removeNeed(id, n.id), e.currentTarget)
                  }
                >
                  Remove<span className="sr-only"> {n.title}</span>
                </button>
                {i === needs.length - 1 && add}
              </dd>
            </Fragment>
          ))}
        </div>
        <div>
          <dt>Needed by</dt>
          <dd>
            {needed_by.length === 0 && <span>No other project</span>}
            {needed_by.map((n) => (
              <Link key={n.id} href={`/projects/${n.id}`}>
                {n.title}
              </Link>
            ))}
          </dd>
        </div>
      </dl>
      {box?.kind === "mark" && (
        <MarkAsk
          mark={box.mark}
          onAct={() => act(() => markProject(id, box.mark))}
          {...common}
        />
      )}
      {box?.kind === "system" && (
        <SystemForm
          title="The system of this project"
          fields={[
            {
              name: "system",
              label: "System",
              value: box.value,
              options: box.choices,
              hint: system.missing
                ? `The TDD names ${system.missing}. When Systems has it, it counts.`
                : "The TDD confirms the system later.",
            },
          ]}
          submit="Save"
          onSubmit={(v) => act(() => chooseSystem(id, v.system))}
          cancelOff={busy}
          {...common}
        />
      )}
      {box?.kind === "need" && (
        <SystemForm
          title="Add a project that this one needs"
          fields={[
            {
              name: "needs",
              label: "Project",
              value: box.choices[0].value,
              options: box.choices,
              hint: "Until it is complete, you get a warning when you start a wave.",
            },
          ]}
          submit="Add"
          onSubmit={(v) => act(() => addNeed(id, v.needs))}
          cancelOff={busy}
          {...common}
        />
      )}
      {!box && error && <p role="alert">{error}</p>}
      <p role="status" className="sys-meta">
        {note}
      </p>
    </section>
  );
}
