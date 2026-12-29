"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { type ProjectsAnswer, waitsText } from "@/lib/progress";
import { readProjects } from "@/lib/projectsApi";
import { Tag } from "./projects/parts";

/**
 * The landing page: the four parts of the product. A client component on purpose
 * (DEC-0009): the browser calls the API, the Node tier holds no data access.
 */
export default function HomePage() {
  // Undefined until the answer comes, and when it does not come: the Projects page shows the error.
  const [answer, setAnswer] = useState<ProjectsAnswer>();

  useEffect(() => {
    readProjects().then(({ data }) => setAnswer(data));
  }, []);

  const count = answer?.projects.length;
  const waits = waitsText(answer?.projects.flatMap((p) => p.waits) ?? []);

  return (
    <main>
      <h1>Meridian</h1>
      <ul className="parts">
        <li>
          <Link href="/projects">Projects</Link>
          <span>Each project goes from a product brief to work orders.</span>
          {count !== undefined && (
            <span>
              {count} {count === 1 ? "project" : "projects"}
              {waits && <Tag kind="you">{waits}</Tag>}
            </span>
          )}
        </li>
        <li>
          <Link href="/systems">Systems</Link>
          <span>
            Each system is a list of modules. Sextant scans each repo and finds
            its modules.
          </span>
        </li>
        <li>
          <Link href="/decisions">Decisions</Link>
          <span>
            The decisions that wait for your review, and the domains they ask
            for.
          </span>
        </li>
      </ul>
    </main>
  );
}
