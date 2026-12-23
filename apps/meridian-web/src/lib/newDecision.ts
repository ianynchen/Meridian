/** The rules of the form "New decision" (MERIDIAN-239): what it starts with, what stops
 * Record, and what it sends. */
import { BOTH, choiceProblem } from "./applies";
import type { Domain } from "./domains";
import type { components } from "./generated/api";
import { type Statement, statementBody, textProblem } from "./revision";

type Scope = components["schemas"]["ScopeEntryOut"];
type DecisionIn = components["schemas"]["DecisionIn"];

/** Nothing in Applies to, so the person must choose. */
export const startNewDecision = (active: Domain[]): Statement => ({
  outcome: "",
  scenario: "",
  reasoning: "",
  applies: [],
  readers: BOTH,
  domain: active[0]?.name ?? "",
});

/** The text that stops Record, or null. */
export const newDecisionProblem = (s: Statement): string | null =>
  textProblem(s) ??
  choiceProblem(s) ??
  (s.domain ? null : "A decision needs an active domain.");

export const newDecisionBody = (s: Statement, scopes: Scope[]): DecisionIn =>
  statementBody(s, scopes);
