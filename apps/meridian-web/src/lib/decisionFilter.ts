import type { components } from "./generated/api";

export type Row = components["schemas"]["PromotedRowOut"];
/** "" = all. */
export type Filter = { domain: string; system: string; module: string };

const has = (r: Row, kind: "system" | "module", name: string) =>
  r.applies.some((a) => a.kind === kind && a.name === name);

/** The rows that pass every filter. A system filter matches a decision with that system
 * as a subject, not one of its modules. */
export function filterRows(rows: Row[], f: Filter): Row[] {
  return rows.filter(
    (r) =>
      (!f.domain || r.domain === f.domain) &&
      (!f.system || has(r, "system", f.system)) &&
      (!f.module || has(r, "module", f.module)),
  );
}

/** The domains, systems and modules that the rows have, by name, sorted. */
export function choices(rows: Row[]) {
  const names = (pick: (r: Row) => string[]) =>
    [...new Set(rows.flatMap(pick))].sort();
  const of = (kind: "system" | "module") => (r: Row) =>
    r.applies.filter((a) => a.kind === kind).map((a) => a.name);
  return {
    domains: names((r) => [r.domain]),
    systems: names(of("system")),
    modules: names(of("module")),
  };
}
