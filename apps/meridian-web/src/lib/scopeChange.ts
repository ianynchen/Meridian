/** The rules of the form "Change what it applies to" (MERIDIAN-232): what stops Change, and
 * what it sends. */
import type { components } from "./generated/api";
import { splitByKind } from "./promotion";

type ScopeEntry = components["schemas"]["ScopeEntryOut"];
type ScopeIn = components["schemas"]["ScopeIn"];

/** The text that stops Change, or null: nothing selected, or the set as it is now. */
export function scopeProblem(
  selected: string[],
  current: string[],
): string | null {
  if (selected.length === 0) return "Select at least one system or module.";
  if (
    selected.length === current.length &&
    selected.every((id) => current.includes(id))
  )
    return "The decision applies to this now.";
  return null;
}

/** The request: the selected ids split by kind. */
export const scopeBody = (selected: string[], scopes: ScopeEntry[]): ScopeIn =>
  splitByKind(selected, scopes);
