/** The rules of the promotion form (MERIDIAN-231): what it starts with, what stops Promote,
 * and what it sends. The form and the page only show and carry these. */
import type { Domain } from "./domains";
import type { components } from "./generated/api";

type Waiting = components["schemas"]["WaitingOut"];
type ScopeEntry = components["schemas"]["ScopeEntryOut"];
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
    applies: p ? p.applies.map((a) => a.id) : [],
    domain: active.some((d) => d.name === w.domain)
      ? w.domain
      : (active[0]?.name ?? ""),
    relation: p?.relation ?? "new",
    target: p?.target?.decision_id ?? null,
    part: p?.part ?? "",
  };
}

/** The text that stops Promote, or null. */
export function problem(s: FormState): string | null {
  if (s.applies.length === 0) return "Select at least one system or module.";
  if (s.relation !== "new" && !s.target)
    return "Select the decision that this one relates to.";
  if (s.relation === "partially_replaces" && s.part.trim() === "")
    return "Name the part that is replaced.";
  return null;
}

/** The request: the checked ids split by kind; a target and a part only where the relation
 * has them. */
export function body(s: FormState, scopes: ScopeEntry[]): PromotionIn {
  const kind = (k: ScopeEntry["kind"]) =>
    s.applies.filter((id) => scopes.find((x) => x.id === id)?.kind === k);
  return {
    systems: kind("system"),
    modules: kind("module"),
    domain: s.domain,
    relation: s.relation,
    target: s.relation === "new" ? null : s.target,
    part: s.relation === "partially_replaces" ? s.part.trim() : null,
  };
}
