import Link from "next/link";
import { Fragment, type ReactNode } from "react";
import {
  closedText,
  nextStep,
  type ProjectProgress,
  plansHref,
  STATE,
  waitsText,
  where,
} from "../../lib/progress";
import { Tag } from "./parts";

/** The stage line of a project, small: one dot for each stage, with its state under it. */
function Strip({ stages }: { stages: ProjectProgress["stages"] }) {
  return (
    <ol className="strip">
      {stages.map((s) => (
        <li key={s.label} className={s.state}>
          <span>{s.label}</span>
          <span>{s.text}</span>
        </li>
      ))}
    </ol>
  );
}

export const To = ({
  href,
  children,
}: {
  href: string | null;
  children: ReactNode;
}) => (href ? <Link href={href}>{children}</Link> : children);

/** Where a project in progress is, with a link for each document and work order. */
export function Where({ project }: { project: ProjectProgress }) {
  const { stages, orders } = where(project);
  return (
    <p>
      {stages.map((s) => (
        <Fragment key={s.text}>
          <b>
            <To href={s.href}>{s.text}</To>.
          </b>{" "}
        </Fragment>
      ))}
      {orders.length > 0 && "Now: "}
      {orders.map((o, i) => (
        <Fragment key={o.id}>
          {i > 0 && "; "}
          <To href={o.href}>{o.id}</To> {o.text}
        </Fragment>
      ))}
      {project.more > 0 && (
        <>
          ; and <Link href={plansHref(project.id)}>{project.more} more</Link>
        </>
      )}
    </p>
  );
}

/** The projects that this one needs, each with its state, and the ones that need it. */
function Dependencies({ project }: { project: ProjectProgress }) {
  const link = (p: { id: string; title: string }) => (
    <Link href={`/projects/${p.id}`}>{p.title}</Link>
  );
  return (
    <>
      {project.needs.length > 0 && (
        <p>
          Depends on{" "}
          {project.needs.map((n, i) => (
            <Fragment key={n.id}>
              {i > 0 && "; "}
              {link(n)}: {n.not_complete ?? "done"}
            </Fragment>
          ))}
        </p>
      )}
      {project.needed_by.length > 0 && (
        <p>
          Needed by{" "}
          {project.needed_by.map((n, i) => (
            <Fragment key={n.id}>
              {i > 0 && ", "}
              {link(n)}
            </Fragment>
          ))}
        </p>
      )}
    </>
  );
}

/** A project of the list: its state, where it is, what the owner can do, and its dependencies.
 * Only one in progress has its stage line. */
export function ProjectRow({ project }: { project: ProjectProgress }) {
  const open = project.state === "in_progress" && !project.error;
  const ended = project.state === "done" || project.state === "stopped";
  const state = STATE[project.state];
  const next = nextStep(project);
  return (
    <li className={open ? undefined : "quiet"}>
      <div className="top">
        <Link href={`/projects/${project.id}`}>{project.title}</Link>
        <Tag kind={state.kind}>{state.text}</Tag>
        <span className="acts">
          {project.waiting > 0 && (
            <Tag kind="you">{waitsText(project.waits)}</Tag>
          )}
          {project.agent_working && <Tag kind="work">agent working</Tag>}
          {next && <To href={next.href}>{next.text}</To>}
        </span>
      </div>
      {project.error ? (
        <p className="not-read">
          Progress not read. Meridian tries again at the next read of the page.
        </p>
      ) : open ? (
        <Where project={project} />
      ) : (
        <p>{closedText(project)}</p>
      )}
      {!ended && <Dependencies project={project} />}
      {open && <Strip stages={project.stages} />}
    </li>
  );
}
