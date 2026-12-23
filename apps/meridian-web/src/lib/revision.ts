/** The rules of the form "Change this decision" (MERIDIAN-223): what it starts with, what a
 * change of the relation does to the texts, what stops Change, and what it sends. */
import { type Domain, startDomain } from "./domains";
import type { components } from "./generated/api";
import { splitByKind } from "./promotion";
import { scopeProblem } from "./scopeChange";

type ScopeEntry = components["schemas"]["ScopeEntryOut"];
type RevisionIn = components["schemas"]["RevisionIn"];

export type RevisionRelation = RevisionIn["relation"];
type Texts = Pick<RevisionIn, "outcome" | "scenario" | "reasoning">;

/** The decision that the form changes: its texts, its domain, and the ids of the systems and
 * modules that a person can select now. */
export type OldDecision = Texts & { domain: string; applies: string[] };

export type RevisionState = OldDecision & {
  relation: RevisionRelation;
  part: string;
};

const EMPTY: Texts = { outcome: "", scenario: "", reasoning: "" };

const sameTexts = (a: Texts, b: Texts): boolean =>
  a.outcome.trim() === b.outcome.trim() &&
  a.scenario.trim() === b.scenario.trim() &&
  a.reasoning.trim() === b.reasoning.trim();

/** The texts that a relation starts with: a replacement says all again; a part or a supplement
 * says only what is new. */
const startTexts = (relation: RevisionRelation, old: Texts): Texts =>
  relation === "replaces"
    ? {
        outcome: old.outcome,
        scenario: old.scenario,
        reasoning: old.reasoning,
      }
    : EMPTY;

export const startRevision = (
  old: OldDecision,
  domains: Domain[],
): RevisionState => ({
  ...startTexts("replaces", old),
  relation: "replaces",
  part: "",
  applies: old.applies,
  domain: startDomain(old.domain, domains),
});

/** The new relation. The texts change with it only while the person edited none of them. */
export const withRelation = (
  s: RevisionState,
  relation: RevisionRelation,
  old: OldDecision,
): RevisionState => ({
  ...s,
  ...(sameTexts(s, startTexts(s.relation, old))
    ? startTexts(relation, old)
    : {}),
  relation,
});

/** The text that stops Change, or null: the refusals of the API, in its order. */
export function revisionProblem(
  s: RevisionState,
  old: OldDecision,
): string | null {
  if (!s.outcome.trim() || !s.scenario.trim() || !s.reasoning.trim())
    return "Write the decision, its context and its reasoning.";
  if (s.relation === "partially_replaces" && !s.part.trim())
    return "Name the part that this decision replaces.";
  if (s.applies.length === 0) return "Select at least one system or module.";
  if (
    s.relation === "replaces" &&
    sameTexts(s, old) &&
    s.domain === old.domain &&
    scopeProblem(s.applies, old.applies)
  )
    return "The text is the same as now.";
  return null;
}

export const revisionBody = (
  s: RevisionState,
  scopes: ScopeEntry[],
): RevisionIn => ({
  outcome: s.outcome.trim(),
  scenario: s.scenario.trim(),
  reasoning: s.reasoning.trim(),
  relation: s.relation,
  part: s.relation === "partially_replaces" ? s.part.trim() : null,
  ...splitByKind(s.applies, scopes),
  domain: s.domain,
});
