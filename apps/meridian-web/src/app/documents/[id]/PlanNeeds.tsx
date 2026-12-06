import Link from "next/link";
import type { components } from "@/lib/generated/api";
import {
  type Need,
  needLine,
  operationsText,
  workOrderParts,
} from "@/lib/needs";
import { Tag } from "../../projects/parts";

type PlanNeedsOut = components["schemas"]["PlanNeedsOut"];

/** The state of a component's plan in its colour; "no plan yet" when it has none. */
function PlanTag({ state }: { state: string | null }) {
  if (!state) return <Tag kind="none">no plan yet</Tag>;
  return <Tag kind={state === "ratified" ? "ok" : "work"}>{state}</Tag>;
}

/** The needed work orders, each a link to its block on the other plan's page. */
function WorkOrderLinks({ need }: { need: Need }) {
  return workOrderParts(need.work_orders).map((p) =>
    p.id ? (
      <Link
        key={p.id}
        className="wo-link"
        aria-label={p.label}
        href={`/documents/${need.plan_id}#block-${p.id}`}
      >
        {p.text}
      </Link>
    ) : (
      p.text
    ),
  );
}

/** The panel near the top of a plan: what its work orders need from other components,
 * and the components that need this plan. Computed when read; it blocks nothing. */
export function PlanNeeds({ needs }: { needs: PlanNeedsOut }) {
  return (
    <section className="panel needs" id="needs">
      <h2>What this plan needs from other components</h2>
      <p>
        Computed from the design: a flow of this component calls an operation
        that a flow of another component implements.
      </p>
      {needs.components.length === 0 ? (
        <p>This plan needs nothing from other components.</p>
      ) : (
        <table>
          <thead>
            <tr>
              <th scope="col">Component</th>
              <th scope="col">Its work orders</th>
              <th scope="col">Through</th>
              <th scope="col">Plan</th>
            </tr>
          </thead>
          <tbody>
            {needs.components.map((n) => (
              <tr key={`${n.component} ${n.gap}`}>
                <th scope="row">
                  {n.component ? (
                    <>
                      {n.component_name}{" "}
                      <span className="id">{n.component}</span>
                    </>
                  ) : (
                    "Not known"
                  )}
                </th>
                <td data-label="Its work orders">
                  {n.gap ?? <WorkOrderLinks need={n} />}
                </td>
                <td data-label="Through">{operationsText(n.operations)}</td>
                <td data-label="Plan">
                  {n.component && <PlanTag state={n.plan_state} />}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <p className="needed-by">
        <strong>Needed by:</strong>{" "}
        {needs.needed_by.length === 0
          ? "no other component."
          : needs.needed_by.map((c, i) => (
              <span key={c.id}>
                {i > 0 && ", "}
                {c.plan_id ? (
                  <Link href={`/documents/${c.plan_id}`}>{c.name}</Link>
                ) : (
                  c.name
                )}{" "}
                <PlanTag state={c.plan_state} />
              </span>
            ))}
      </p>
    </section>
  );
}

/** The `Needs` row of a work order: one line for each component it needs. */
export function WorkOrderNeeds({ needs }: { needs: Need[] }) {
  if (needs.length === 0) return <>nothing from other components</>;
  return needs.map((n) => (
    <div key={`${n.component} ${n.gap}`}>
      {n.gap ? (
        needLine(n)
      ) : (
        <>
          {n.component_name} <WorkOrderLinks need={n} />{" "}
          <PlanTag state={n.plan_state} />
        </>
      )}
    </div>
  ));
}
