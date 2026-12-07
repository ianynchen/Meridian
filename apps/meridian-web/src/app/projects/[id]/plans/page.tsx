"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import {
  BOX_H,
  BOX_W,
  boxState,
  cycleText,
  layout,
  leadText,
} from "@/lib/depmap";
import type { components } from "@/lib/generated/api";
import { createApi, errorDetail } from "@/lib/generated/client";
import { problemHref } from "@/lib/integrationPlan";
import { type Project, projectOf, type Summary } from "@/lib/projects";
import { typeName } from "@/lib/readable";
import { reviewProblem } from "@/lib/systemReview";
import { notReadText, Tag, tally, useDetails, waitsText } from "../../parts";
import { IntegrationPlan } from "./IntegrationPlan";
import { SystemReview } from "./SystemReview";
import { WorkQueue } from "./WorkQueue";

type ComponentsOut = components["schemas"]["ComponentsOut"];
type Component = ComponentsOut["components"][number];

/** Where a component's box goes: its plan, its low-level TDD, or the TDD it starts from. */
function hrefOf(c: Component, tdd: Summary): string {
  return `/documents/${c.plan_id ?? c.low_level_id ?? tdd.id}`;
}

function stepName(step: number | null): string {
  return step === null ? "In a cycle" : `Step ${step}`;
}

/** A component's tags: the state of its plan, and what waits on the owner. */
function Tags({ c }: { c: Component }) {
  const state = boxState(c);
  return (
    <>
      <Tag kind={state.kind}>{state.text}</Tag>
      {c.waiting > 0 && (
        <Tag kind="you">
          {c.waiting} {c.waiting === 1 ? "waits" : "wait"}
        </Tag>
      )}
    </>
  );
}

/** The names of `ids`, each with the tag of a component that has no plan yet. */
function Names({ ids, all }: { ids: string[]; all: Component[] }) {
  if (ids.length === 0) return <>nothing</>;
  return ids.map((id, i) => {
    const c = all.find((x) => x.id === id);
    const state = c && boxState(c);
    return (
      <span key={id}>
        {i > 0 && ", "}
        {c?.name ?? id}
        {state?.kind === "none" && (
          <>
            {" "}
            <Tag kind="none">{state.text}</Tag>
          </>
        )}
      </span>
    );
  });
}

/** The map: one column for each step, a box for each component, an arrow from a
 * component to each one that needs it. It scrolls sideways when it is wider than the page. */
function DepMap({ data, tdd }: { data: ComponentsOut; tdd: Summary }) {
  const map = layout(
    data.components,
    data.edges as [string, string][],
    data.cycles,
  );
  const named = new Map(data.components.map((c) => [c.id, c]));
  return (
    <div className="depmap">
      <div style={{ width: map.width }}>
        <div className="depmap-steps">
          {map.columns.map((col) => (
            <span key={col.step ?? "cycle"} style={{ left: col.x }}>
              {stepName(col.step)}
            </span>
          ))}
        </div>
        <div className="depmap-field" style={{ height: map.height }}>
          <svg
            width={map.width}
            height={map.height}
            viewBox={`0 0 ${map.width} ${map.height}`}
            aria-hidden="true"
          >
            <defs>
              <marker
                id={`depmap-head-${tdd.id}`}
                viewBox="0 0 8 8"
                refX="8"
                refY="4"
                markerUnits="userSpaceOnUse"
                markerWidth="9"
                markerHeight="9"
                orient="auto"
              >
                <path d="M0 0 L8 4 L0 8 z" />
              </marker>
              <marker
                id={`depmap-cycle-${tdd.id}`}
                className="cycle"
                viewBox="0 0 8 8"
                refX="8"
                refY="4"
                markerUnits="userSpaceOnUse"
                markerWidth="9"
                markerHeight="9"
                orient="auto"
              >
                <path d="M0 0 L8 4 L0 8 z" />
              </marker>
            </defs>
            {map.arrows.map((a) => (
              <path
                key={`${a.from} ${a.to}`}
                d={a.d}
                className={a.cycle ? "cycle" : undefined}
                markerEnd={`url(#depmap-${a.cycle ? "cycle" : "head"}-${tdd.id})`}
              />
            ))}
          </svg>
          {map.boxes.map((b) => {
            const c = named.get(b.id) as Component;
            return (
              <Link
                key={b.id}
                href={hrefOf(c, tdd)}
                className="depmap-box"
                style={{ left: b.x, top: b.y, width: BOX_W, height: BOX_H }}
              >
                <strong>{c.name}</strong>
                <span className="with-tags">
                  <Tags c={c} />
                </span>
                <span className="sr-only">
                  {" "}
                  {stepName(c.step)}.
                  {c.needs.length > 0 && (
                    <>
                      {" "}
                      Needs <Names ids={c.needs} all={data.components} />.
                    </>
                  )}
                </span>
              </Link>
            );
          })}
        </div>
      </div>
    </div>
  );
}

/** On a phone the map is a list: the same components, grouped by step, each with what it
 * needs. */
function StepList({ data, tdd }: { data: ComponentsOut; tdd: Summary }) {
  const steps = [...new Set(data.components.map((c) => c.step))].sort(
    (a, b) => (a ?? Number.POSITIVE_INFINITY) - (b ?? Number.POSITIVE_INFINITY),
  );
  return (
    <ol className="depmap-list">
      {steps.map((step) => (
        <li key={step ?? "cycle"}>
          <h3>{stepName(step)}</h3>
          <ul>
            {data.components
              .filter((c) => c.step === step)
              .map((c) => (
                <li key={c.id} className="depmap-item">
                  <span className="with-tags">
                    <Link href={hrefOf(c, tdd)}>{c.name}</Link>
                    <Tags c={c} />
                  </span>
                  {c.needs.length > 0 && (
                    <span>
                      Needs <Names ids={c.needs} all={data.components} />
                    </span>
                  )}
                </li>
              ))}
          </ul>
        </li>
      ))}
    </ol>
  );
}

/** The plans of one TDD, under its title when the project has several TDDs. */
function TddPlans({
  tdd,
  data,
  titled,
  onChange,
}: {
  tdd: Summary;
  data: ComponentsOut | "failed" | undefined;
  titled: boolean;
  onChange: () => void;
}) {
  return (
    <section className="tdd-plans">
      {titled && (
        <h2 className="tdd-title">
          <Link href={`/documents/${tdd.id}`}>{tdd.title}</Link>
        </h2>
      )}
      {data === undefined ? (
        <p className="lead">Reading the components…</p>
      ) : data === "failed" ? (
        <p role="alert">
          The components could not be read.{" "}
          <Link href={`/documents/${tdd.id}`}>Open the TDD.</Link>
        </p>
      ) : data.components.length === 0 ? (
        <p className="lead">The TDD has no components yet.</p>
      ) : (
        <TddMap tdd={tdd} data={data} onChange={onChange} />
      )}
    </section>
  );
}

/** The lead, the cycle row first, the map, what must be done before the work can start, the
 * integration plan, the work queue, and the list of plans. `onChange` reads the components
 * again. */
function TddMap({
  tdd,
  data,
  onChange,
}: {
  tdd: Summary;
  data: ComponentsOut;
  onChange: () => void;
}) {
  const name = (id: string) =>
    data.components.find((c) => c.id === id)?.name ?? id;
  const plans = data.components.filter((c) => c.plan_id);
  // The review's line goes before "The integration plan is not ratified.", its cause.
  const review = reviewProblem(data);
  const problems = data.problems.map((p) => ({
    text: p.text,
    href: problemHref(p),
  }));
  if (review) {
    const at = data.problems.findIndex(
      (p) => p.kind === "integration-plan-not-ratified",
    );
    problems.splice(at < 0 ? problems.length : at, 0, review);
  }
  return (
    <>
      <p className="lead">{leadText(data.components)}</p>
      {data.cycles.length === 0 ? (
        <p className="no-cycle">No cycle between the components.</p>
      ) : (
        data.cycles.map((cycle) => (
          <p key={cycle.join(" ")} className="cycle-row">
            <Link href={`/documents/${tdd.id}`}>
              {cycleText(cycle.map(name))}
            </Link>
          </p>
        ))
      )}
      <DepMap data={data} tdd={tdd} />
      <StepList data={data} tdd={tdd} />

      <h2 className="plans-part">Before the work can start</h2>
      {problems.length === 0 ? (
        <p>
          Ready: every component has a ratified plan, there is no cycle, and
          nothing is missing.
        </p>
      ) : (
        <ul className="problems">
          {problems.map(({ text, href }) => (
            <li key={text}>{href ? <Link href={href}>{text}</Link> : text}</li>
          ))}
        </ul>
      )}

      <h2 className="plans-part" id="integration-plan">
        Integration plan
      </h2>
      <IntegrationPlan tddId={tdd.id} data={data} onChange={onChange} />
      <SystemReview tddId={tdd.id} data={data} onChange={onChange} />

      <h2 className="plans-part">Work queue</h2>
      <WorkQueue tddId={tdd.id} data={data} />

      <h2 className="plans-part">Plans</h2>
      {plans.length === 0 ? (
        <p>No component has a plan yet.</p>
      ) : (
        <table className="plans-list">
          <thead>
            <tr>
              <th scope="col">Plan</th>
              <th scope="col">State</th>
              <th scope="col">Work orders</th>
              <th scope="col">Needs</th>
            </tr>
          </thead>
          <tbody>
            {plans.map((c) => (
              <tr key={c.id}>
                <th scope="row">
                  <Link href={`/documents/${c.plan_id}`}>{c.name}</Link>
                </th>
                <td data-label="State">
                  <Tag kind={c.plan_state === "ratified" ? "ok" : "work"}>
                    {c.plan_state}
                  </Tag>
                </td>
                <td data-label="Work orders">{c.work_order_count}</td>
                <td data-label="Needs">
                  <Names ids={c.needs} all={data.components} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  );
}

/**
 * The plans of a project (spec "The Plans page"): a dependency map in build steps for each
 * TDD, what must be done before the work can start, and the list of plans. Computed by the
 * API when read; nothing here changes data. A client component on purpose (DEC-0009).
 */
export default function PlansPage() {
  const { id } = useParams<{ id: string }>();
  const [project, setProject] = useState<Project | null>(null);
  const [error, setError] = useState("");
  const [maps, setMaps] = useState<Record<string, ComponentsOut | "failed">>(
    {},
  );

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

  const tdds = (project?.documents ?? []).filter((d) => d.doc_type === "tdd");
  const tddIds = tdds.map((t) => t.id).join(" ");
  useEffect(() => {
    let live = true;
    const put = (tdd: string, value: ComponentsOut | "failed") =>
      live && setMaps((prev) => ({ ...prev, [tdd]: value }));
    for (const tdd of tddIds ? tddIds.split(" ") : [])
      createApi()
        .GET("/documents/{document_id}/components", {
          params: { path: { document_id: tdd } },
        })
        .then(({ data }) => put(tdd, data ?? "failed"))
        .catch(() => put(tdd, "failed"));
    return () => {
      live = false;
    };
  }, [tddIds]);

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

  const { waiting, first, reading, notRead } = tally(
    project.documents,
    details,
    failed,
  );

  return (
    <main className="plans-page">
      <p className="crumb">
        <Link href="/projects">Projects</Link> /{" "}
        <Link href={`/projects/${project.id}`}>{project.title}</Link>
      </p>
      <div className="head">
        <h1>Plans</h1>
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
      {tdds.length === 0 ? (
        <p className="lead">
          The plans start from the TDD. This project has no TDD yet.
        </p>
      ) : (
        tdds.map((t) => (
          <TddPlans
            key={t.id}
            tdd={t}
            data={maps[t.id]}
            titled={tdds.length > 1}
            onChange={() =>
              // read again after the integration plan starts; on a failure the page keeps what it has
              void createApi()
                .GET("/documents/{document_id}/components", {
                  params: { path: { document_id: t.id } },
                })
                .then(
                  ({ data }) =>
                    data && setMaps((prev) => ({ ...prev, [t.id]: data })),
                )
                .catch(() => undefined)
            }
          />
        ))
      )}
    </main>
  );
}
