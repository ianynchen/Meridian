"use client";

import Link from "next/link";
import { useState } from "react";
import type { Filter } from "@/lib/progress";
import { readProjects } from "@/lib/projectsApi";
import { useWatched } from "../useWatched";
import { ProjectList } from "./ProjectList";

const read = () => readProjects();
const always = () => true;

/** All projects by system, with their progress; the server calculates it. A client component on
 * purpose (DEC-0009). */
export default function ProjectsPage() {
  const { data, error } = useWatched(read, always);
  const [filter, setFilter] = useState<Filter | null>(null);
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
      {data && (
        <ProjectList answer={data} filter={filter} onFilter={setFilter} />
      )}
    </main>
  );
}
