/** The rules of the promotion form (MERIDIAN-231): what it starts with, what stops Promote,
 * and what it sends. The form and the page only show and carry these. */
import {
  BOTH,
  type Choice,
  choiceBody,
  choiceProblem,
  onlyReader,
  type Work,
} from "./applies";
import { type Domain, startDomain } from "./domains";
import type { components } from "./generated/api";

type Waiting = components["schemas"]["WaitingOut"];
type ScopeEntry = components["schemas"]["ScopeEntryOut"];
type Target = components["schemas"]["RelationTargetOut"];
type PromotionIn = components["schemas"]["PromotionIn"];

export type RelationKind = PromotionIn["relation"];

export type FormState = Choice & {
  domain: string;
  relation: RelationKind;
  target: string | null;
  part: string;
};

/** The form at open: the proposal checked; without one, nothing checked and a new decision.
 * Both read it. The domain is the decision's own when it is active, else the first active one. */
export function initial(w: Waiting, domains: Domain[]): FormState {
  const p = w.proposal;
  return {
    applies: p ? p.applies.filter((a) => a.confirmed).map((a) => a.id) : [],
    readers: BOTH,
    domain: startDomain(
      w.domain,
      domains.filter((d) => d.active),
    ),
    relation: p?.relation ?? "new",
    target: p?.target?.decision_id ?? null,
    part: p?.part ?? "",
  };
}

/** "applies to api, worker", or "applies to nothing yet"; a module that no person has
 * confirmed says so, and so does a decision with only one reader. */
export const appliesTo = (
  list: { name: string; confirmed: boolean }[],
  readers: Work[] = BOTH,
): string =>
  (list.length === 0
    ? "applies to nothing yet"
    : `applies to ${list
        .map(
          (x) =>
            x.name +
            (x.confirmed ? "" : " (waits for confirmation in Systems)"),
        )
        .join(", ")}`) + onlyReader(readers);

/** The text that stops Promote, or null. A relation needs a target that is in `targets`
 * (null: not loaded yet). */
export function problem(s: FormState, targets: Target[] | null): string | null {
  const missing = choiceProblem(s);
  if (missing) return missing;
  if (s.relation !== "new" && !targets?.some((t) => t.decision_id === s.target))
    return "Select the decision that this one relates to.";
  if (s.relation === "partially_replaces" && s.part.trim() === "")
    return "Name the part that is replaced.";
  return null;
}

/** The request: the checked ids split by kind; a target and a part only where the relation
 * has them. */
export function body(s: FormState, scopes: ScopeEntry[]): PromotionIn {
  return {
    ...choiceBody(s, scopes),
    domain: s.domain,
    relation: s.relation,
    target: s.relation === "new" ? null : s.target,
    part: s.relation === "partially_replaces" ? s.part.trim() : null,
  };
}
