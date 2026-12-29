import type { components } from "./generated/api";
import { workOrderParts } from "./needs";
import type { PlansOut } from "./progress";
import { typeName } from "./readable";
import { REVIEW_WORDS, reviewedAt } from "./systemReview";

type ComponentsOut = components["schemas"]["ComponentsOut"];
type NotReady = components["schemas"]["NotReadyOut"];
type Plan = components["schemas"]["IntegrationPlanOut"];
type Waits = components["schemas"]["WaitsOut"];
type Problem = components["schemas"]["ProblemOut"];

// The title of every integration plan (one per TDD, its title fixed by the declaration).
const TITLE = "Integration plan";

const plural = (n: number, one: string, many: string) =>
  `${n} ${n === 1 ? one : many}`;

/** The state of the Plans page's "Integration plan" section: the start rule, the button, or
 * the plan. A plan with no work order (a run wrote nothing) shows the button again, unless
 * its run works or its suggestion (the run's plan) waits. */
export function sectionState(
  data: ComponentsOut,
): "blocked" | "ready" | "exists" {
  const plan = data.integration_plan;
  if (
    plan &&
    (plan.work_order_count > 0 || plan.waiting_suggestions > 0 || plan.running)
  )
    return "exists";
  return data.integration_ready.ready ? "ready" : "blocked";
}

/** Each component that has no ratified plan yet: "Meridian API: no plan". */
export function notYetLines(notReady: NotReady[]): string[] {
  return notReady.map((n) => `${n.name}: ${n.reason}`);
}

/** The lead line of a blocked section with no component listed: the API's start rule (the
 * TDD is a draft, or its decisions are not recorded); it also describes the off button. Null while a component is listed: that list is the lead. */
export function startRule(data: ComponentsOut): string | null {
  const { not_ready, reason } = data.integration_ready;
  return not_ready.length === 0 && reason ? `${reason}.` : null;
}

/** Why the button is off, next to it. Null with no component listed: the lead line
 * (`startRule`) says why, and the button points at it. */
export function offReason(data: ComponentsOut): string | null {
  if (data.integration_ready.not_ready.length === 0) return null;
  return `Off until all ${data.components.length} plans are ratified.`;
}

/** "9 system scenarios · 4 work orders · 2 items wait on you". With no work order yet: what
 * the plan waits for, the run or its suggestion. `waits`: of the project; nothing is said to wait on
 * the owner of a marked one, and a part that was not read is left out. */
export function countsLine(plan: Plan, waits: PlansOut["waits"]): string {
  if (plan.work_order_count === 0 && plan.running)
    return "The agent is writing it";
  if (
    plan.work_order_count === 0 &&
    plan.waiting_suggestions > 0 &&
    waits !== "nobody"
  )
    return "A suggestion waits on you";
  const items = plan.waiting_items;
  const counts = [
    plural(plan.scenario_count, "system scenario", "system scenarios"),
    plural(plan.work_order_count, "work order", "work orders"),
  ];
  if (waits !== "not read")
    counts.push(
      items === 0
        ? "nothing waits on you"
        : `${plural(items, "item waits", "items wait")} on you`,
    );
  return counts.join(" · ");
}

/** The waits of an integration work order under each component's name, each id a link to
 * its block on the component's plan (text when the component has no plan). */
export function waitGroups(waits: Waits[]): {
  name: string;
  // `label`: the full id of a run's last part ("to 04")
  parts: { text: string; href: string | null; label?: string }[];
}[] {
  return waits.map((w) => {
    const plans = new Map(w.work_orders.map((o) => [o.id, o.plan_id]));
    return {
      name: w.name,
      parts: workOrderParts(w.work_orders.map((o) => o.id)).map((p) => {
        const plan = p.id ? plans.get(p.id) : null;
        return {
          text: p.text,
          href: plan ? `/documents/${plan}#block-${p.id}` : null,
          label: p.label,
        };
      }),
    };
  });
}

/** Where a routed item came from: the review of all plans (`reviewAt`: the time of its
 * finding; `item`: whether it is open and gates Ratify, which its further words say), the
 * integration plan, or a child of the given type. */
export function originText(
  origin: string | null,
  childType?: string,
  reviewAt?: string,
  item?: { open: boolean; gates: boolean },
): string {
  if (reviewAt)
    return [
      `From the ${REVIEW_WORDS} (${reviewedAt(reviewAt)}).`,
      item?.open && item.gates
        ? "It holds the integration plan's Ratify until it is closed."
        : "",
      item?.open ? "A reject is final while nothing changes." : "",
    ]
      .filter(Boolean)
      .join(" ");
  if (origin === TITLE) return "From the integration plan";
  return `From the ${childType ? typeName(childType) : "child document"} of ${origin}`;
}

/** Where a line of "Before the work can start" links: its document; the "not written" line,
 * which has none yet, to the Plans page's "Integration plan" section; else no link. */
export function problemHref(p: Problem): string | null {
  if (p.document_id) return `/documents/${p.document_id}`;
  return p.kind === "no-integration-plan" ? "#integration-plan" : null;
}

/** An integration work order that waits for no other work order of this plan: its
 * `depends_on` is empty, so the page says "nothing in this plan". */
export function dependsOnNothing(
  fields: { [key: string]: unknown } | null | undefined,
): boolean {
  return !!fields && !String(fields.depends_on ?? "").trim();
}
