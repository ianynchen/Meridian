"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import type { components } from "@/lib/generated/api";
import { createApi, errorDetail } from "@/lib/generated/client";

type Summary = components["schemas"]["DocumentSummary"];

/**
 * The documents list. A client component on purpose (DEC-0009): the browser
 * calls the API, the Node tier holds no data access.
 */
export default function DocumentsPage() {
  const [documents, setDocuments] = useState<Summary[] | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    createApi()
      .GET("/documents")
      .then(({ data, error: apiError }) => {
        if (data) setDocuments(data);
        else setError(errorDetail(apiError));
      })
      .catch((e: unknown) => setError(String(e)));
  }, []);

  return (
    <main>
      <h1>Meridian</h1>
      <p>
        <Link href="/documents/new">New PRD</Link>
      </p>
      {error && <p role="alert">{error}</p>}
      {documents === null && !error && <p>Loading…</p>}
      <ul>
        {documents
          // each FRD is listed under its PRD, indented
          ?.filter((d) => !d.parent_id)
          .flatMap((d) => [d, ...documents.filter((c) => c.parent_id === d.id)])
          .map((d) => (
            <li
              key={d.id}
              style={d.parent_id ? { marginLeft: "2em" } : undefined}
            >
              <Link href={`/documents/${d.id}`}>{d.title}</Link> — {d.state}
              {d.running_run && " — agent working"}
            </li>
          ))}
      </ul>
    </main>
  );
}
