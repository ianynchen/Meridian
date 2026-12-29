"use client";

import Link from "next/link";
import { useState } from "react";
import {
  type Filter,
  filterText,
  groups,
  lead,
  type ProjectsAnswer,
  shown,
} from "@/lib/progress";
import { readProjects } from "@/lib/projectsApi";
import { useWatched } from "../useWatched";
import { ProjectRow } from "./ProjectRow";

const read = () => readProjects();
const always = () => true;
const FILTERS: Filter[] = ["waits", "ready"];

function List({ answer }: { answer: ProjectsAnswer }) {
  const [filter, setFilter] = useState<Filter | null>(null);
  const { projects, counts } = answer;
  const found = shown(projects, filter);
  if (projects.length === 0)
    return (
      <p className="lead">
        No project yet. A project starts with a product brief.
      </p>
    );
  return (
    <>
      <div className="totals">
        <p>{lead(counts)}</p>
        {FILTERS.map((f) => (
          <button
            key={f}
            type="button"
            aria-pressed={filter === f}
            onClick={() => setFilter(filter === f ? null : f)}
          >
            {filterText(f, counts[f])}
          </button>
        ))}
      </div>
      {filter && found.length === 0 && (
        <p className="lead">
          {filter === "waits"
            ? "No project waits on you now."
            : "No project is ready to start now."}{" "}
          Press “{filterText(filter, counts[filter])}” again to see all
          projects.
        </p>
      )}
      {groups(found).map((g) => (
        <section key={g.name} className="group">
          <h2>{g.href ? <Link href={g.href}>{g.name}</Link> : g.name}</h2>
          <ul className="projects">
            {g.projects.map((p) => (
              <ProjectRow key={p.id} project={p} />
            ))}
          </ul>
        </section>
      ))}
    </>
  );
}

/** All projects by system, with their progress; the server calculates it. A client component on
 * purpose (DEC-0009). */
export default function ProjectsPage() {
  const { data, error } = useWatched(read, always);
  return (
    <main className="projects-page">
      <div className="head">
        <h1>Projects</h1>
        <Link href="/projects/new" className="button">
          New project
        </Link>
      </div>
      {!data && error && (
        <p role="alert">
          The projects could not be read: {error}. Meridian tries again every 10
          seconds.
        </p>
      )}
      <p role="status" className="sys-meta stale">
        {data &&
          error &&
          "The last read failed, so this list can be old. Meridian tries again every 10 seconds."}
      </p>
      {!data && !error && <p className="lead">Loading…</p>}
      {data && <List answer={data} />}
    </main>
  );
}
