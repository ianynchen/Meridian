import { recordsToRows, type SubField } from "./edits";

// The API's markdown carries a `<!-- mdid:… -->` marker before every block (block ids for
// tools); readers do not need them.
export function readable(markdown: string): string {
  return markdown.replace(/<!-- mdid:[^>]*-->\n?/g, "");
}

// The file name of a document's Markdown export: its type and title, in lower case with
// hyphens; a letter of any script stays ("Converter adapter", "low-level-tdd" -> "low-level-tdd-converter-adapter.md").
export function exportFileName(title: string, docType: string): string {
  const slug = title
    .toLowerCase()
    .replace(/[^\p{L}\p{N}]+/gu, "-")
    .replace(/^-+|-+$/g, "");
  return `${docType}${slug ? `-${slug}` : ""}.md`;
}

// A cited parent passage as `<section>: <start of its text>`, on one line; its id when
// the parent has no such passage.
export function cited(
  id: string,
  passages: { block_id: string; section: string; text: string }[],
  max = 120,
): string {
  const p = passages.find((x) => x.block_id === id);
  if (!p) return id;
  const text = p.text.replace(/\s+/g, " ").trim();
  return `${p.section}: ${text.length > max ? `${text.slice(0, max).trimEnd()}…` : text}`;
}

// A document type id as a reader names it: an abbreviation in capitals ("frd" -> "FRD",
// "low-level-tdd" -> "low-level TDD"), any other word as it is ("plan").
export function typeName(id: string): string {
  const parts = id.split("-");
  const word = parts.pop() ?? "";
  const last = ABBREVIATIONS[word] ?? word;
  return parts.length ? `${parts.join("-")} ${last}` : last;
}

// A `records` field as a table: one column per sub-field, one row per record (R2).
export function recordsTable(
  value: unknown,
  subs: SubField[],
): { columns: string[]; rows: string[][] } {
  return {
    columns: subs.map((s) => s.name),
    rows: recordsToRows(value, subs).map((r) => subs.map((s) => r[s.name])),
  };
}

// The words of a field name that are abbreviations, as a reader writes them.
const ABBREVIATIONS: Record<string, string> = {
  nfr: "NFR",
  nfrs: "NFRs",
  prd: "PRD",
  frd: "FRD",
  tdd: "TDD",
};

// A field's name as a label: its words apart, an abbreviation in capitals, the first
// letter a capital ("owns_data" -> "Owns data", "nfr_fit" -> "NFR fit"). The stored name
// stays as it is.
export function fieldLabel(name: string): string {
  const words = name
    .split("_")
    .map((w) => ABBREVIATIONS[w] ?? w)
    .join(" ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}
