import Link from "next/link";
import {
  type Filter,
  filterText,
  groups,
  lead,
  type ProjectsAnswer,
  shown,
} from "../../lib/progress";
import { ProjectRow } from "./ProjectRow";

const FILTERS: Filter[] = ["waits", "ready"];
const NO_MATCH: Record<Filter, string> = {
  waits: "No project waits on you now.",
  ready: "No project is ready to start now.",
};

/** The counts with the two filters, and the projects that the filter shows, by system. */
export function ProjectList({
  answer: { projects, counts },
  filter,
  onFilter,
}: {
  answer: ProjectsAnswer;
  filter: Filter | null;
  onFilter: (filter: Filter | null) => void;
}) {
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
            onClick={() => onFilter(filter === f ? null : f)}
          >
            {filterText(f, counts[f])}
          </button>
        ))}
      </div>
      <p role="status" className="lead">
        {filter &&
          found.length === 0 &&
          `${NO_MATCH[filter]} Press “${filterText(filter, counts[filter])}” again to see all projects.`}
      </p>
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
