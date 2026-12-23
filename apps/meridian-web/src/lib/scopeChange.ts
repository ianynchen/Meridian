/** The rules of the form "Change what it applies to" (MERIDIAN-232): what it starts with, and
 * what stops Change. */
import { type Choice, choiceProblem, sameChoice, type Work } from "./applies";
import type { components } from "./generated/api";

type ScopeEntry = components["schemas"]["ScopeEntryOut"];

/** The text that stops Change, or null: an incomplete choice, or the one as it is now. */
export const scopeProblem = (choice: Choice, current: Choice): string | null =>
  choiceProblem(choice) ??
  (sameChoice(choice, current) ? "The decision applies to this now." : null);

/** What a decision declares now, as a person can select it; an entry that has no row any more
 * (a removed module) is left out, so the form compares what it can show. */
export const currentChoice = (
  d: { applies: { id: string }[]; readers: Work[] },
  scopes: ScopeEntry[],
): Choice => ({
  applies: d.applies
    .map((a) => a.id)
    .filter((id) => scopes.some((s) => s.id === id)),
  readers: d.readers,
});
