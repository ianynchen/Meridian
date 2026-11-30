import { fieldsToText } from "./edits";
import type { components } from "./generated/api";
import { cited, readable } from "./readable";

export type BlockOut = components["schemas"]["BlockOut"];
export type SectionOut = components["schemas"]["SectionOut"];
export type PassageOut = components["schemas"]["PassageOut"];

// An item block reads `label — field: value; …`; lists show comma-separated, a shape
// as `behavioural — given: …; when: …; then: …`; a cited parent passage as
// `<section>: <start of its text>`.
export function blockText(
  b: BlockOut,
  sec: SectionOut,
  passages: PassageOut[],
): string {
  if (!b.fields) return readable(b.markdown ?? "");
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
  const text = fieldsToText(shown, shapeFields);
  return `${b.label} — ${Object.entries(text)
    .map(([k, v]) =>
      shapeFields.includes(k)
        ? `${k}: ${v.replace(/^shape: (.*)\n?/, "$1 — ").replace(/\n/g, "; ")}`
        : `${k}: ${sec.list_fields.includes(k) ? v.replace(/\n/g, ", ") : v}`,
    )
    .join("; ")}`;
}
