import { fieldsToText } from "./edits";
import type { components } from "./generated/api";
import { cited, readable } from "./readable";

export type BlockOut = components["schemas"]["BlockOut"];
export type SectionOut = components["schemas"]["SectionOut"];
export type PassageOut = components["schemas"]["PassageOut"];

// The fields of an item block as (name, text) pairs: lists show comma-separated, a shape
// as `behavioural — given: …; when: …; then: …`, a cited parent passage as
// `<section>: <start of its text>`. Null for a narrative block.
export function blockParts(
  b: BlockOut,
  sec: SectionOut,
  passages: PassageOut[],
): [string, string][] | null {
  if (!b.fields) return null;
  const shapeFields = sec.shape_fields;
  const shown = Object.fromEntries(
    Object.entries(b.fields)
      .filter(([k]) => !(k in sec.record_fields))
      .map(([k, v]) => [
        k,
        sec.block_fields.includes(k) && v != null
          ? [v].flat().map((x) => cited(String(x), passages, 60))
          : v,
      ]),
  );
  return Object.entries(fieldsToText(shown, shapeFields)).map(([k, v]) => [
    k,
    shapeFields.includes(k)
      ? v.replace(/^shape: (.*)\n?/, "$1 — ").replace(/\n/g, "; ")
      : sec.list_fields.includes(k)
        ? v.replace(/\n/g, ", ")
        : v,
  ]);
}

// An item block on one line: `label — field: value; …`; a narrative block: its text.
export function blockText(
  b: BlockOut,
  sec: SectionOut,
  passages: PassageOut[],
): string {
  const parts = blockParts(b, sec, passages);
  if (!parts) return readable(b.markdown ?? "");
  return `${b.label} — ${parts.map(([k, v]) => `${k}: ${v}`).join("; ")}`;
}
