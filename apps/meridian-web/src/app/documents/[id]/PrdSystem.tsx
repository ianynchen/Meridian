import Link from "next/link";
import { useEffect, useState } from "react";
import type { ProjectProgress } from "@/lib/progress";
import { readProject } from "@/lib/projectsApi";

/** The system of the project that the PRD `prdId` starts, beside the title. Nothing until it is
 * read, and when it cannot be read: the project page shows the error. */
export function PrdSystem({ prdId }: { prdId: string }) {
  const [system, setSystem] = useState<ProjectProgress["system"]>();
  useEffect(() => {
    let live = true;
    readProject(prdId).then(({ data }) => live && setSystem(data?.system));
    return () => {
      live = false;
    };
  }, [prdId]);
  if (!system) return null;
  return (
    <span className="sys-meta">
      System:{" "}
      {system.id ? (
        <Link href={`/systems/${system.id}`}>{system.name}</Link>
      ) : (
        "not known yet"
      )}{" "}
      · <Link href={`/projects/${prdId}`}>Project page</Link>
    </span>
  );
}
