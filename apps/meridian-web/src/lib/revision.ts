/** The rules of the form "Change this decision" (MERIDIAN-223): what it starts with, what a
 * change of the relation does to the texts, what stops Change, and what it sends. */
import { type Choice, choiceBody, choiceProblem, sameChoice } from "./applies";
import { type Domain, startDomain } from "./domains";
import type { components } from "./generated/api";

type ScopeEntry = components["schemas"]["ScopeEntryOut"];
type RevisionIn = components["schemas"]["RevisionIn"];

export type RevisionRelation = RevisionIn["relation"];
export type Texts = Pick<RevisionIn, "outcome" | "scenario" | "reasoning">;

/** What a person writes and selects of a decision. */
export type Statement = Texts & Choice & { domain: string };

/** The decision that the form changes: what it says now, as a person can select it. */
export type OldDecision = Statement;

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
  readers: old.readers,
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

/** The text that stops a decision with a blank text, or null. */
export const textProblem = (t: Texts): string | null =>
  t.outcome.trim() && t.scenario.trim() && t.reasoning.trim()
    ? null
    : "Write the decision, its context and its reasoning.";

/** The part of a request that carries what a person wrote and selected. */
export const statementBody = (s: Statement, scopes: ScopeEntry[]) => ({
  outcome: s.outcome.trim(),
  scenario: s.scenario.trim(),
  reasoning: s.reasoning.trim(),
  ...choiceBody(s, scopes),
  domain: s.domain,
});

/** The text that stops Change, or null: the refusals of the API, in its order. */
export function revisionProblem(
  s: RevisionState,
  old: OldDecision,
): string | null {
  const blank = textProblem(s);
  if (blank) return blank;
  if (s.relation === "partially_replaces" && !s.part.trim())
    return "Name the part that this decision replaces.";
  const missing = choiceProblem(s);
  if (missing) return missing;
  if (
    s.relation === "replaces" &&
    sameTexts(s, old) &&
    s.domain === old.domain &&
    sameChoice(s, old)
  )
    return "The text is the same as now.";
  return null;
}

export const revisionBody = (
  s: RevisionState,
  scopes: ScopeEntry[],
): RevisionIn => ({
  ...statementBody(s, scopes),
  relation: s.relation,
  part: s.relation === "partially_replaces" ? s.part.trim() : null,
});
