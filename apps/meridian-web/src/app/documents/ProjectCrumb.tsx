"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { createApi } from "@/lib/generated/client";
import { type Project, projectOf } from "@/lib/projects";

/** The project that holds the document: null until the documents list answers, and when it
 * does not answer. */
export function useProject(documentId: string): Project | null {
  const [project, setProject] = useState<Project | null>(null);
  useEffect(() => {
    let live = true;
    createApi()
      .GET("/documents")
      .then(({ data }) => {
        if (live && data) setProject(projectOf(data, documentId) ?? null);
      })
      .catch(() => {
        // The link to the projects list is enough to go back.
      });
    return () => {
      live = false;
    };
  }, [documentId]);
  return project;
}

/** The way back from a document to its project, then the document's type: "Projects /
 * <project> / low-level TDD"; a plan and the integration plan go through the project's plans
 * ("... / Plans / plan"). It shows no project while `useProject` has none. */
export function ProjectCrumb({
  project,
  type,
}: {
  project: Project | null;
  type: string;
}) {
  return (
    <p className="crumb">
      <Link href="/projects">Projects</Link>
      {project && (
        <>
          {" / "}
          <Link href={`/projects/${project.id}`}>{project.title}</Link>
          {(type === "plan" || type === "integration plan") && (
            <>
              {" / "}
              <Link href={`/projects/${project.id}/plans`}>Plans</Link>
            </>
          )}
        </>
      )}
      {" / "}
      {type}
    </p>
  );
}
