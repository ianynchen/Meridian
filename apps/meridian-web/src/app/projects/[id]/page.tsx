"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { createApi, errorDetail } from "@/lib/generated/client";
import {
  componentCount,
  componentsOf,
  laterStages,
  type Project,
  planOf,
  projectOf,
  type Summary,
} from "@/lib/projects";
import { typeName } from "@/lib/readable";
import {
  type Detail,
  notReadText,
  StateTag,
  Tag,
  tally,
  useDetails,
  waitingIn,
  waitsText,
} from "../parts";

/** One stage of the chain: its documents with their states, or where it starts. */
function Node({
  label,
  docs,
  before,
  details,
}: {
  label: string;
  docs: Summary[];
  // The documents of the stage before: a stage with no document starts on that page.
  before: Summary[];
  details: Record<string, Detail>;
}) {
  const waits = docs.some((d) => waitingIn(details, d.id));
  const state =
    docs.length === 0
      ? "none"
      : docs.every((d) => d.state === "ratified")
        ? "ok"
        : "work";
  return (
    <li className={waits ? `${state} waits` : state}>
      <h2>{label}</h2>
      {docs.length === 0 && (
        <p>
          <Tag kind="none">not started</Tag>{" "}
          {before.length > 0 && (
            <Link href={`/documents/${before[0].id}`}>
              Start it on the {typeName(before[0].doc_type)} page
            </Link>
          )}
        </p>
      )}
      {docs.map((d) => {
        const waiting = waitingIn(details, d.id);
        return (
          <p key={d.id}>
            <Link href={`/documents/${d.id}`}>{d.title}</Link>
            <StateTag doc={d} />
            {waiting ? <Tag kind="you">{waitsText(waiting)}</Tag> : null}
          </p>
        );
      })}
    </li>
  );
}

/** The plan of one component in the map: its link and state, or how to start it. A plan
 * starts from a ratified low-level TDD, on that document's page. */
function PlanCell({
  plan,
  lowLevel,
  details,
}: {
  plan: Summary | undefined;
  lowLevel: Summary | undefined;
  details: Record<string, Detail>;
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
  const waits = waitingIn(details, plan.id);
  return (
    <div className="with-tags">
      <Link href={`/documents/${plan.id}`}>Plan</Link>
      <StateTag doc={plan} />
      {waits ? <Tag kind="you">{waitsText(waits)}</Tag> : null}
    </div>
  );
}

/**
 * One project as a map (owner decision 2026-11-30; all seven steps 2026-12-03): the chain
 * from the product brief to the work orders, then one line of work for each component of
 * the TDD. A project is a root PRD
 * and the documents under it. A client component on purpose (DEC-0009).
 */
export default function ProjectPage() {
  const { id } = useParams<{ id: string }>();
  const [project, setProject] = useState<Project | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let live = true;
    createApi()
      .GET("/documents")
      .then(({ data, error: apiError }) => {
        if (!live) return;
        if (!data) return setError(errorDetail(apiError));
        const found = projectOf(data, id);
        if (found) setProject(found);
        else setError("No project has this id.");
      })
      .catch((e: unknown) => live && setError(String(e)));
    return () => {
      live = false;
    };
  }, [id]);

  const { details, failed } = useDetails(project?.documents ?? []);

  if (error)
    return (
      <main>
        <p role="alert">{error}</p>
      </main>
    );
  if (!project)
    return (
      <main>
        <p>Loading…</p>
      </main>
    );

  const of = (type: string) =>
    project.documents.filter((d) => d.doc_type === type);
  const [prd] = of("prd");
  const brief = details[prd.id]?.document;
  const tdds = of("tdd");
  const components = tdds.flatMap((t) =>
    details[t.id]
      ? componentsOf(details[t.id]).map((c) => ({ ...c, tdd: t }))
      : [],
  );
  const lowLevel = of("low-level-tdd");
  const ratified = lowLevel.filter((d) => d.state === "ratified").length;
  const { waiting, first, reading, notRead } = tally(
    project.documents,
    details,
    failed,
  );

  return (
    <main>
      <p className="crumb">
        <Link href="/projects">Projects</Link>
      </p>
      <div className="head">
        <h1>{project.title}</h1>
        {reading ? (
          <span>Reading the documents…</span>
        ) : first ? (
          <Link href={`/documents/${first.id}`} className="you">
            {waitsText(waiting)}
            {notReadText(notRead)}. Open the first: {first.title} (
            {typeName(first.doc_type)})
          </Link>
        ) : (
          <span>Nothing waits on you{notReadText(notRead)}</span>
        )}
      </div>

      <ol className="chain" aria-label="From the brief to the work orders">
        <li className="ok">
          <h2>Product brief</h2>
          <p>
            <a href="#brief">The problem and what we want to do</a>
          </p>
        </li>
        <Node label="PRD" docs={of("prd")} before={[]} details={details} />
        <Node
          label="FRD"
          docs={of("frd")}
          before={of("prd")}
          details={details}
        />
        <Node label="TDD" docs={tdds} before={of("frd")} details={details} />
        {laterStages(project, componentCount(tdds, details)).map((st) => {
          const waits = st.docs.reduce(
            (n, d) => n + (waitingIn(details, d.id) ?? 0),
            0,
          );
          return (
            <li
              key={st.label}
              className={waits ? `${st.state} waits` : st.state}
            >
              <h2>{st.label}</h2>
              <p>
                <Tag kind={st.state}>
                  {st.state === "nb" ? "not built yet" : st.text}
                </Tag>
                {waits ? (
                  <>
                    {" "}
                    <Tag kind="you">{waitsText(waits)}</Tag>
                  </>
                ) : null}
              </p>
              {st.state !== "nb" &&
                components.length > 0 &&
                (st.label === "Plans" ? (
                  <p>
                    <Link
                      href={`/projects/${project.id}/plans`}
                      aria-label="Plans: see the map of the plans"
                    >
                      See the map
                    </Link>
                  </p>
                ) : (
                  <p>
                    <a
                      href="#components"
                      aria-label={`${st.label}: see the table of components`}
                    >
                      See the table
                    </a>
                  </p>
                ))}
            </li>
          );
        })}
      </ol>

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
                    <Link href={`/projects/${project.id}/plans`}>Plan</Link>
                  </th>
                  <th scope="col">
                    Work orders <Tag kind="nb">not built yet</Tag>
                  </th>
                </tr>
              </thead>
              <tbody>
                {components.map((c) => {
                  const doc = lowLevel.find((d) => d.id === c.child?.id);
                  const waits = doc ? waitingIn(details, doc.id) : null;
                  return (
                    <tr key={`${c.tdd.id}-${c.id}`}>
                      <th scope="row">
                        {c.name} <span className="id">{c.id}</span>
                      </th>
                      <td>
                        <div className="with-tags">
                          {doc ? (
                            <>
                              <Link href={`/documents/${doc.id}`}>
                                {doc.title}
                              </Link>
                              <StateTag doc={doc} />
                              {waits ? (
                                <Tag kind="you">{waitsText(waits)}</Tag>
                              ) : null}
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
                      <td>
                        <PlanCell
                          plan={doc ? planOf(project, doc.id) : undefined}
                          lowLevel={doc}
                          details={details}
                        />
                      </td>
                      <td className="nb">
                        <span className="sr-only">not built yet</span>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            <p className="narrow-only">Work orders: not built yet.</p>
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
