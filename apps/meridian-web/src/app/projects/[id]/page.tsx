"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { type ReactNode, useCallback } from "react";
import {
  hrefOf,
  nextStep,
  ordersOf,
  type ProjectProgress,
  plansHref,
  waitsOnDocument,
  waitsText,
} from "@/lib/progress";
import {
  componentsOf,
  type Project,
  planOf,
  projectOf,
  type Summary,
} from "@/lib/projects";
import { readDocuments, readProject } from "@/lib/projectsApi";
import type { Read } from "@/lib/promptsApi";
import { typeName } from "@/lib/readable";
import { useWatched } from "../../useWatched";
import { To } from "../ProjectRow";
import { StateTag, Tag, useDetails, waitingIn } from "../parts";
import { ProjectFacts } from "./ProjectFacts";

type Stage = ProjectProgress["stages"][number];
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

/** What waits on the owner, or the next step, at the right of the title. */
function Next({ project }: { project: ProjectProgress }) {
  if (project.error) return <span>Progress not read</span>;
  const [first] = project.waits;
  const text = waitsText(project);
  if (first)
    return (
      <Link href={hrefOf(project.id, first) ?? "#components"} className="you">
        {text}. Open the first: {first.text}
      </Link>
    );
  const step = nextStep(project);
  return (
    <span>
      Nothing waits on you
      {step && (
        <>
          . <To href={step.href}>{step.text}</To>
        </>
      )}
    </span>
  );
}

/** One stage of the chain that has its own documents: each with its state, or where it starts. */
function Node({
  stage,
  docs,
  before,
  waits,
}: {
  stage: Stage;
  docs: Summary[];
  // The documents of the stage before: a stage with no document starts on that page.
  before: Summary[];
  waits: (id: string) => ReactNode;
}) {
  return (
    <li
      className={
        docs.some((d) => waits(d.id)) ? `${stage.state} waits` : stage.state
      }
    >
      <h2>{stage.label}</h2>
      {docs.length === 0 && (
        <p>
          <Tag kind="none">{stage.text}</Tag>{" "}
          {before.length > 0 && (
            <Link href={`/documents/${before[0].id}`}>
              Start it on the {typeName(before[0].doc_type)} page
            </Link>
          )}
        </p>
      )}
      {docs.map((d) => (
        <p key={d.id}>
          <Link href={`/documents/${d.id}`}>{d.title}</Link>
          <StateTag doc={d} />
          {waits(d.id)}
        </p>
      ))}
    </li>
  );
}

/** One stage after the TDD: how far it is, and where its parts are. */
function LaterNode({
  stage,
  waits,
  children,
}: {
  stage: Stage;
  waits: boolean;
  children: ReactNode;
}) {
  return (
    <li className={waits ? `${stage.state} waits` : stage.state}>
      <h2>{stage.label}</h2>
      <p>
        <Tag kind={stage.state}>{stage.text}</Tag>
        {waits && <Tag kind="you">waits on you</Tag>}
      </p>
      {children && <p>{children}</p>}
    </li>
  );
}

/** The plan of one component in the map: its link and state, or how to start it. A plan
 * starts from a ratified low-level TDD, on that document's page. */
function PlanCell({
  plan,
  lowLevel,
  waits,
}: {
  plan: Summary | undefined;
  lowLevel: Summary | undefined;
  waits: (id: string) => ReactNode;
}) {
  if (!lowLevel) return null;
  if (!plan)
    return (
      <div className="with-tags">
        <Tag kind="none">not started</Tag>
        {lowLevel.state === "ratified" && (
          <Link href={`/documents/${lowLevel.id}`}>
            Start it on the low-level TDD page
          </Link>
        )}
      </div>
    );
  return (
    <div className="with-tags">
      <Link href={`/documents/${plan.id}`}>Plan</Link>
      <StateTag doc={plan} />
      {waits(plan.id)}
    </div>
  );
}

/**
 * One project as a map (owner decision 2026-11-30; all seven steps 2026-12-03): the chain
 * from the product brief to the work orders, what a person decided about it, then one line of
 * work for each component of the TDD. The server calculates the progress. A client component on
 * purpose (DEC-0009).
 */
export default function ProjectPage() {
  const { id } = useParams<{ id: string }>();
  const read = useCallback(() => readBoth(id), [id]);
  const { data, error, refresh } = useWatched(read, always);
  const { details, failed } = useDetails(data?.project.documents ?? []);

  if (!data)
    return <main>{error ? <p role="alert">{error}</p> : <p>Loading…</p>}</main>;

  const { project, progress } = data;
  const of = (type: string) =>
    project.documents.filter((d) => d.doc_type === type);
  const waits = (doc: string) => {
    const text = waitsOnDocument(progress, doc, waitingIn(details, doc));
    return text && <Tag kind="you">{text}</Tag>;
  };
  const stage = (label: string) =>
    progress.stages.find((s) => s.label === label);
  const [prd, frd, tdd, low, plans, orders] = [
    "PRD",
    "FRD",
    "TDD",
    "Low-level TDDs",
    "Plans",
    "Work orders",
  ].map(stage);
  const brief = details[project.id]?.document;
  const tdds = of("tdd");
  const components = tdds.flatMap((t) =>
    details[t.id]
      ? componentsOf(details[t.id]).map((c) => ({ ...c, tdd: t }))
      : [],
  );
  const lowLevel = of("low-level-tdd");
  const ratified = lowLevel.filter((d) => d.state === "ratified").length;
  const integration = progress.by_component.some((c) => c.id === "integration");

  return (
    <main>
      <p className="crumb">
        <Link href="/projects">Projects</Link>
      </p>
      <div className="head">
        <h1>{project.title}</h1>
        <Next project={progress} />
      </div>
      <p role="status" className="sys-meta stale">
        {error &&
          "The last read failed, so this page can be old. Meridian tries again every 10 seconds."}
      </p>

      {progress.error ? (
        <>
          <p role="alert">
            The progress of this project could not be read. Meridian tries again
            every 10 seconds. Its documents:
          </p>
          <ul>
            {project.documents.map((d) => (
              <li key={d.id}>
                <Link href={`/documents/${d.id}`}>{d.title}</Link> (
                {typeName(d.doc_type)}) <StateTag doc={d} />
              </li>
            ))}
          </ul>
        </>
      ) : (
        <ol className="chain" aria-label="From the brief to the work orders">
          <li className="ok">
            <h2>Product brief</h2>
            <p>
              <a href="#brief">The problem and what we want to do</a>
            </p>
          </li>
          {prd && (
            <Node stage={prd} docs={of("prd")} before={[]} waits={waits} />
          )}
          {frd && (
            <Node
              stage={frd}
              docs={of("frd")}
              before={of("prd")}
              waits={waits}
            />
          )}
          {tdd && (
            <Node stage={tdd} docs={tdds} before={of("frd")} waits={waits} />
          )}
          {low && (
            <LaterNode stage={low} waits={lowLevel.some((d) => waits(d.id))}>
              {components.length > 0 && (
                <a
                  href="#components"
                  aria-label="Low-level TDDs: see the table of components"
                >
                  See the table
                </a>
              )}
            </LaterNode>
          )}
          {plans && (
            <LaterNode
              stage={plans}
              waits={[...of("plan"), ...of("integration-plan")].some((d) =>
                waits(d.id),
              )}
            >
              {components.length > 0 && (
                <Link
                  href={plansHref(id)}
                  aria-label="Plans: see the map of the plans"
                >
                  See the map
                </Link>
              )}
            </LaterNode>
          )}
          {orders && (
            <LaterNode
              stage={orders}
              waits={progress.waits.some((w) => w.work_order)}
            >
              {progress.orders > 0 && (
                <Link href={plansHref(id)}>See the work queue</Link>
              )}
            </LaterNode>
          )}
        </ol>
      )}

      <ProjectFacts project={progress} tddId={tdds[0]?.id} refresh={refresh} />

      <section className="panel" id="components">
        <h2>From the TDD, one line of work for each component</h2>
        {tdds.length === 0 ? (
          <p>The components come from the TDD. This project has no TDD yet.</p>
        ) : tdds.some((t) => !details[t.id] && !failed.has(t.id)) ? (
          <p>Reading the components…</p>
        ) : tdds.some((t) => failed.has(t.id)) ? (
          <p role="alert">The TDD could not be read. Open its page.</p>
        ) : components.length === 0 ? (
          <p>The TDD has no components yet.</p>
        ) : (
          <>
            <p>
              {lowLevel.length} of {components.length} components have a
              low-level TDD. {ratified} {ratified === 1 ? "is" : "are"}{" "}
              ratified.
            </p>
            <table>
              <thead>
                <tr>
                  <th scope="col">Component</th>
                  <th scope="col">Low-level TDD</th>
                  <th scope="col">
                    <Link href={plansHref(id)}>Plan</Link>
                  </th>
                  <th scope="col">Work orders</th>
                </tr>
              </thead>
              <tbody>
                {components.map((c) => {
                  const doc = lowLevel.find((d) => d.id === c.child?.id);
                  const built = ordersOf(progress, c.id);
                  return (
                    <tr key={`${c.tdd.id}-${c.id}`}>
                      <th scope="row">
                        {c.name} <span className="id">{c.id}</span>
                      </th>
                      <td data-label="Low-level TDD">
                        <div className="with-tags">
                          {doc ? (
                            <>
                              <Link href={`/documents/${doc.id}`}>
                                {doc.title}
                              </Link>
                              <StateTag doc={doc} />
                              {waits(doc.id)}
                            </>
                          ) : (
                            <>
                              <Tag kind="none">not started</Tag>
                              <Link
                                href={`/documents/${c.tdd.id}#section-${details[c.tdd.id]?.child_item_section}`}
                              >
                                Start it on the TDD page
                              </Link>
                            </>
                          )}
                        </div>
                      </td>
                      <td data-label="Plan">
                        <PlanCell
                          plan={doc ? planOf(project, doc.id) : undefined}
                          lowLevel={doc}
                          waits={waits}
                        />
                      </td>
                      <td data-label="Work orders">
                        <Tag kind={built.kind}>{built.text}</Tag>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            {integration && (
              <p>
                Integration work orders:{" "}
                {ordersOf(progress, "integration").text}.
              </p>
            )}
          </>
        )}
      </section>

      <section id="brief">
        <h2>Product brief</h2>
        {brief ? (
          <dl>
            <dt>The problem users face today</dt>
            <dd>{brief.brief_problem || "Not given."}</dd>
            <dt>What we want to do</dt>
            <dd>{brief.brief_proposal || "Not given."}</dd>
          </dl>
        ) : (
          <p>Reading the brief…</p>
        )}
      </section>
    </main>
  );
}
