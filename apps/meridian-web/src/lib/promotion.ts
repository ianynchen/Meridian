/** The rules of the promotion form (MERIDIAN-231): what it starts with, what stops Promote,
 * and what it sends. The form and the page only show and carry these. */
import type { Domain } from "./domains";
import type { components } from "./generated/api";

type Waiting = components["schemas"]["WaitingOut"];
type ScopeEntry = components["schemas"]["ScopeEntryOut"];
type Target = components["schemas"]["RelationTargetOut"];
type PromotionIn = components["schemas"]["PromotionIn"];

export type RelationKind = PromotionIn["relation"];

export type FormState = {
  applies: string[];
  domain: string;
  relation: RelationKind;
  target: string | null;
  part: string;
};

/** The form at open: the proposal checked; without one, nothing checked and a new decision.
 * The domain is the decision's own when it is active, else the first active one. */
export function initial(w: Waiting, domains: Domain[]): FormState {
  const active = domains.filter((d) => d.active);
  const p = w.proposal;
  return {
    applies: p ? p.applies.filter((a) => a.confirmed).map((a) => a.id) : [],
    domain: active.some((d) => d.name === w.domain)
      ? w.domain
      : (active[0]?.name ?? ""),
    relation: p?.relation ?? "new",
    target: p?.target?.decision_id ?? null,
    part: p?.part ?? "",
  };
}

/** "applies to api, worker", or "applies to nothing yet"; a module that no person has
 * confirmed says so. */
export const appliesTo = (
  list: { name: string; confirmed: boolean }[],
): string =>
  list.length === 0
    ? "applies to nothing yet"
    : `applies to ${list
        .map(
          (x) =>
            x.name +
            (x.confirmed ? "" : " (waits for confirmation in Systems)"),
        )
        .join(", ")}`;

/** The text that stops Promote, or null. A relation needs a target that is in `targets`
 * (null: not loaded yet). */
export function problem(s: FormState, targets: Target[] | null): string | null {
  if (s.applies.length === 0) return "Select at least one system or module.";
  if (s.relation !== "new" && !targets?.some((t) => t.decision_id === s.target))
    return "Select the decision that this one relates to.";
  if (s.relation === "partially_replaces" && s.part.trim() === "")
    return "Name the part that is replaced.";
  return null;
}

/** The checked ids split by kind, as the requests of a promotion and of a change of scope
 * carry them. */
export const splitByKind = (ids: string[], scopes: ScopeEntry[]) => {
  const kind = (k: ScopeEntry["kind"]) =>
    ids.filter((id) => scopes.find((x) => x.id === id)?.kind === k);
  return { systems: kind("system"), modules: kind("module") };
};

/** The request: the checked ids split by kind; a target and a part only where the relation
 * has them. */
export function body(s: FormState, scopes: ScopeEntry[]): PromotionIn {
  return {
    ...splitByKind(s.applies, scopes),
    domain: s.domain,
    relation: s.relation,
    target: s.relation === "new" ? null : s.target,
    part: s.relation === "partially_replaces" ? s.part.trim() : null,
  };
}
