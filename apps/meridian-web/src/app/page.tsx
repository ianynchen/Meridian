"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { createApi } from "@/lib/generated/client";
import { projects, type Summary } from "@/lib/projects";
import { Tag, tally, useDetails, waitsText } from "./projects/parts";

/**
 * The landing page: the four parts of the product. A client component on purpose
 * (DEC-0009): the browser calls the API, the Node tier holds no data access.
 */
export default function HomePage() {
  // Every document; null until the answer comes, and when it does not come.
  const [documents, setDocuments] = useState<Summary[] | null>(null);

  useEffect(() => {
    createApi()
      .GET("/documents")
      .then(({ data }) => data && setDocuments(data))
      .catch(() => {
        // The Projects page shows the error; here the entry only has no count.
      });
  }, []);

  const { details, failed } = useDetails(documents ?? []);
  const count = documents && projects(documents).length;
  const { waiting, reading } = tally(documents ?? [], details, failed);

  return (
    <main>
      <h1>Meridian</h1>
      <ul className="parts">
        <li>
          <Link href="/projects">Projects</Link>
          <span>Each project goes from a product brief to work orders.</span>
          {count !== null && (
            <span>
              {count} {count === 1 ? "project" : "projects"}
              {!reading && waiting > 0 && (
                <Tag kind="you">{waitsText(waiting)}</Tag>
              )}
            </span>
          )}
        </li>
        <li>
          <Link href="/systems">Systems</Link>
          <span>
            Each system with its issue tracker and its call graph from Sextant.
          </span>
          <Tag kind="nb">not built yet</Tag>
        </li>
        <li>
          <Link href="/decisions">Decisions</Link>
          <span>The decisions that Binnacle holds, from every project.</span>
          <Tag kind="nb">not built yet</Tag>
        </li>
        <li>
          <Link href="/entities">Entities</Link>
          <span>
            The entities that Binnacle holds: services, components and the other
            things that the documents name.
          </span>
          <Tag kind="nb">not built yet</Tag>
        </li>
      </ul>
    </main>
  );
}
