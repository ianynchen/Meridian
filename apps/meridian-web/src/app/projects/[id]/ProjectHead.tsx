import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  hrefOf,
  nextStep,
  type ProjectProgress,
  waitsText,
} from "@/lib/progress";
import { To } from "../ProjectRow";

/** What waits on the owner in the project, or the next step: text only on the page of that step. */
export function Next({ project }: { project: ProjectProgress }) {
  const here = usePathname();
  if (project.error) return <span>Progress not read</span>;
  const [first] = project.waits;
  if (first)
    return (
      <Link
        href={hrefOf(project.id, first) ?? `/projects/${project.id}`}
        className="you"
      >
        {waitsText(project.waits)}. Open the first: {first.text}
      </Link>
    );
  const step = nextStep(project);
  return (
    <span>
      Nothing waits on you
      {step && (
        <>
          . <To href={step.href === here ? null : step.href}>{step.text}</To>
        </>
      )}
    </span>
  );
}

/** The head of a page of the project. `error`: of the last read; the page then has the read before
 * it. */
export function ProjectHead({
  title,
  project,
  error,
}: {
  title: string;
  project: ProjectProgress;
  error: string;
}) {
  return (
    <>
      <div className="head">
        <h1>{title}</h1>
        <Next project={project} />
      </div>
      <p role="status" className="sys-meta stale">
        {error &&
          "The last read failed, so this page can be old. Meridian tries again every 10 seconds."}
      </p>
    </>
  );
}
