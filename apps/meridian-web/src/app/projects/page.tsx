"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { createApi, errorDetail } from "@/lib/generated/client";
import {
  componentsOf,
  type Project,
  projects,
  type Stage,
  stages,
} from "@/lib/projects";
import { notReadText, Tag, tally, useDetails, waitsText } from "./parts";

/** The stage line of a project, small: one dot for each stage, with its state under it. */
function Strip({ stages: list }: { stages: Stage[] }) {
  return (
    <ol className="strip">
      {list.map((s) => (
        <li key={s.label} className={s.state}>
          <span>{s.label}</span>
          <span>{s.text}</span>
        </li>
      ))}
    </ol>
  );
}

/** The projects list: each project with its stage line and what waits on the owner; the
 * projects that wait come first. A client component on purpose (DEC-0009). */
export default function ProjectsPage() {
  const [list, setList] = useState<Project[] | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    createApi()
      .GET("/documents")
      .then(({ data, error: apiError }) => {
        if (data) setList(projects(data));
        else setError(errorDetail(apiError));
      })
      .catch((e: unknown) => setError(String(e)));
  }, []);

  const { details, failed } = useDetails(
    (list ?? []).flatMap((p) => p.documents),
  );
  const rows = (list ?? []).map((project) => {
    const t = tally(project.documents, details, failed);
    // The count when each document is read or failed; null while one is in progress.
    const waiting = t.reading ? null : t.waiting;
    const tdd = project.documents.find((d) => d.doc_type === "tdd");
    const total =
      tdd && details[tdd.id] ? componentsOf(details[tdd.id]).length : null;
    return { project, waiting, total, notRead: t.notRead };
  });
  // The projects that wait on the owner first; the list order within each group.
  const sorted = [
    ...rows.filter((r) => r.waiting),
    ...rows.filter((r) => !r.waiting),
  ];
  const waitingProjects = rows.filter((r) => r.waiting).length;

  return (
    <main>
      <div className="head">
        <h1>Projects</h1>
        <Link href="/projects/new" className="button">
          New project
        </Link>
      </div>
      {error && <p role="alert">{error}</p>}
      {list === null && !error && <p className="lead">Loading…</p>}
      {list?.length === 0 && (
        <p className="lead">
          No project yet. A project starts with a product brief.
        </p>
      )}
      {list && list.length > 0 && (
        <>
          <p className="lead">
            {list.length} {list.length === 1 ? "project" : "projects"}.{" "}
            {rows.some((r) => r.waiting === null)
              ? "Reading the documents…"
              : waitingProjects === 0
                ? "Nothing waits on you."
                : `${waitingProjects} ${waitingProjects === 1 ? "waits" : "wait"} on you.`}
          </p>
          <ul className="projects">
            {sorted.map(({ project, waiting, total, notRead }) => (
              <li key={project.id}>
                <div>
                  <Link href={`/projects/${project.id}`}>{project.title}</Link>
                  {project.documents.some((d) => d.running_run) && (
                    <Tag kind="work">agent working</Tag>
                  )}
                  {waiting === null ? null : waiting > 0 ? (
                    <Tag kind="you">
                      {waitsText(waiting)}
                      {notReadText(notRead)}
                    </Tag>
                  ) : (
                    <span>Nothing waits on you{notReadText(notRead)}</span>
                  )}
                </div>
                <Strip stages={stages(project, total)} />
              </li>
            ))}
          </ul>
        </>
      )}
    </main>
  );
}
