import { useCallback } from "react";
import type { ProjectProgress } from "@/lib/progress";
import { type Project, projectOf } from "@/lib/projects";
import { readDocuments, readProject } from "@/lib/projectsApi";
import type { Read } from "@/lib/promptsApi";
import { useWatched } from "../../useWatched";

type Found = { progress: ProjectProgress; project: Project };

/** The progress and the documents of one project, read together so that they agree. */
async function readBoth(id: string): Promise<Read<Found>> {
  const [progress, documents] = await Promise.all([
    readProject(id),
    readDocuments(),
  ]);
  const project = documents.data && projectOf(documents.data, id);
  if (progress.data && project)
    return { data: { progress: progress.data, project }, error: "" };
  return {
    error: progress.error || documents.error || "No project has this id.",
  };
}

const always = () => true;

/** One project, read again each 10 seconds. */
export function useProjectRead(id: string) {
  const read = useCallback(() => readBoth(id), [id]);
  return useWatched(read, always);
}
