/** What a person declares of a decision in each form that puts one in force (MERIDIAN-239):
 * what it applies to, and who reads it. */
import type { components } from "./generated/api";

type Scope = components["schemas"]["ScopeEntryOut"];
type AppliesBody = Pick<
  components["schemas"]["ScopeIn"],
  "everything" | "systems" | "modules" | "readers"
>;

export type Work = AppliesBody["readers"][number];
/** Ids of entries of the catalog, and the readers. */
export type Choice = { applies: string[]; readers: Work[] };

export const BOTH: Work[] = ["design", "code"];

export const isEverything = (s: Pick<Scope, "kind">): boolean =>
  s.kind === "everything";

/** The choice after one box changed. Everything takes the others out. */
export function toggled(
  c: Choice,
  scopes: Scope[],
  id: string,
  on: boolean,
): Choice {
  const others = c.applies.filter((x) => x !== id);
  const all = scopes.some((s) => s.id === id && isEverything(s));
  return { ...c, applies: on ? [...(all ? [] : others), id] : others };
}

/** The text that stops the submit, or null: the refusals of the API, in its order. */
export function choiceProblem(c: Choice): string | null {
  if (c.applies.length === 0)
    return "Select Everything, or at least one system or module.";
  if (c.readers.length === 0) return "Select who reads it.";
  return null;
}

const sameSet = (a: string[], b: string[]): boolean =>
  a.length === b.length && a.every((x) => b.includes(x));

export const sameChoice = (a: Choice, b: Choice): boolean =>
  sameSet(a.applies, b.applies) && sameSet(a.readers, b.readers);

/** The part of a request that carries the choice: the ids split by kind, and the readers. */
export function choiceBody(c: Choice, scopes: Scope[]): AppliesBody {
  const of = (kind: Scope["kind"]) =>
    c.applies.filter((id) => scopes.find((s) => s.id === id)?.kind === kind);
  return {
    everything: of("everything").length > 0,
    systems: of("system"),
    modules: of("module"),
    readers: c.readers,
  };
}

/** " · design only", or nothing when both read it. */
export const onlyReader = (readers: Work[]): string =>
  readers.length === 1 ? ` · ${readers[0]} only` : "";

/** "Shop, api", "everything · design only", "not pinned". */
export const scopeText = (
  applies: { name: string }[],
  readers: Work[],
): string =>
  (applies.map((a) => a.name).join(", ") || "not pinned") + onlyReader(readers);
