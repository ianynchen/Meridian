/**
 * The contents list of a scanned document (MERIDIAN-139): its `##` and `###` headings, in
 * order. The Markdown component gives the drawn headings these slugs by their order, so a
 * contents link always finds its heading.
 */

export type Heading = { depth: 2 | 3; text: string; slug: string };

/** A heading's text as it is drawn: `code`, *emphasis*, ~~strike~~ and [link](url) give
 * their words; a mark that wraps no text (`order_service`, `a * b`) stays. */
function plain(text: string): string {
  return text
    .replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/`([^`]*)`/g, "$1")
    .replace(/(\*\*|~~)(?=\S)(.+?)\1/g, "$2")
    .replace(/\*(?=\S)(.+?)\*/g, "$1")
    .replace(/(^|[^\p{L}\p{N}])(__?)(?=\S)(.+?)\2(?![\p{L}\p{N}])/gu, "$1$3")
    .trim();
}

/** The `##` and `###` ATX headings outside fenced code, each with a unique slug. */
export function headings(markdown: string): Heading[] {
  const out: Heading[] = [];
  const seen = new Map<string, number>();
  let fence: string | null = null;
  for (const line of markdown.split("\n")) {
    const mark = line.match(/^ {0,3}(`{3,}|~{3,})/)?.[1];
    if (mark && (fence === null || mark.startsWith(fence))) {
      fence = fence === null ? mark : null;
      continue;
    }
    if (fence !== null) continue;
    const m = line.match(/^ {0,3}(#{2,3})[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$/);
    if (!m) continue;
    const text = plain(m[2]);
    const base =
      text
        .toLowerCase()
        .replace(/[^\p{L}\p{N}]+/gu, "-")
        .replace(/^-+|-+$/g, "") || "section";
    const n = (seen.get(base) ?? 0) + 1;
    seen.set(base, n);
    out.push({
      depth: m[1].length as 2 | 3,
      text,
      slug: n === 1 ? base : `${base}-${n}`,
    });
  }
  return out;
}
