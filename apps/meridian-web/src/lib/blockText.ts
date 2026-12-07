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

type IdTarget = {
  blockId: string;
  section: string | null;
  documentId?: string;
};

/** Where each item id goes: the block of an item of this document (with its section, so
 * the page can open it), or the block of an item of the parent (section null), found from
 * the start of its passage (`<id> — …`), or the block of an item of a document higher up
 * (section null, with its `documentId`). */
export function idTargets(
  sections: SectionOut[],
  passages: PassageOut[],
  itemPlaces: Record<string, { document_id: string; block_id: string }> = {},
): Map<string, IdTarget> {
  const targets = new Map<string, IdTarget>();
  for (const [id, p] of Object.entries(itemPlaces))
    targets.set(id, {
      blockId: p.block_id,
      section: null,
      documentId: p.document_id,
    });
  for (const p of passages) {
    const id = /^(\S+) — /.exec(p.text)?.[1];
    if (id) targets.set(id, { blockId: p.block_id, section: null });
  }
  for (const s of sections)
    for (const b of s.blocks)
      if (b.fields && b.label.trim())
        targets.set(b.label, { blockId: b.block_id, section: s.id });
  return targets;
}

// The field that names an item: its heading on the page (DESIGN: the name comes first).
const NAME_FIELDS = ["title", "name"];

/** The name of an item block: its `title`, else its `name`; "" for an item with neither
 * and for a narrative block. */
export function blockName(b: BlockOut): string {
  for (const f of NAME_FIELDS) {
    const v = b.fields?.[f];
    if (typeof v === "string" && v.trim()) return v.trim();
  }
  return "";
}

/** The fields of an item as the page shows them under its heading: in the declared order
 * of the section (a field that the declaration does not name comes last), without the
 * name field and without a field that has no value. Null for a narrative block. */
export function shownParts(
  b: BlockOut,
  sec: SectionOut,
  passages: PassageOut[],
): [string, string][] | null {
  const parts = blockParts(b, sec, passages);
  if (!parts) return null;
  const name = blockName(b) ? NAME_FIELDS.find((f) => b.fields?.[f]) : null;
  const place = (k: string) => {
    const at = sec.item_fields.indexOf(k);
    return at === -1 ? sec.item_fields.length : at;
  };
  return parts
    .filter(([k, v]) => k !== name && v.trim() !== "" && b.fields?.[k] != null)
    .sort(([a], [z]) => place(a) - place(z));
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
