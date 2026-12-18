import type { BlockOut } from "./blockText";

/** The id of the Research section (research.md §4.1). */
export const RESEARCH = "research";

/** A claim's status as the page says it; the stored value stays as it is. */
export const STATUS_WORDS: Record<string, string> = {
  verified: "verified in the code or a decision",
  cited: "cited from the web",
  owner: "from the owner",
  "nothing-found": "nothing found",
  skipped: "skipped",
};

export type ClaimGroup = { subject: string; blocks: BlockOut[] };

/** The claims by subject, in the order of the first claim of each subject. */
export function claimGroups(blocks: BlockOut[]): ClaimGroup[] {
  const groups = new Map<string, BlockOut[]>();
  for (const b of blocks) {
    const subject = String(b.fields?.subject ?? "").trim();
    groups.set(subject, [...(groups.get(subject) ?? []), b]);
  }
  return [...groups].map(([subject, blocks]) => ({ subject, blocks }));
}

/** The GitHub address of a code cite `github.com/<owner>/<repo>@<commit>:<path>#L<a>-L<b>`;
 * null for a cite that has no page (a recorded decision, another host). */
export function evidenceHref(cite: string): string | null {
  const m =
    /^github\.com\/([^/@\s]+\/[^/@\s]+)@([0-9a-f]+):([^#\s]+)(#L\d+(?:-L\d+)?)?$/.exec(
      cite,
    );
  return m
    ? `https://github.com/${m[1]}/blob/${m[2]}/${m[3]}${m[4] ?? ""}`
    : null;
}

/** The address of `url` when it is an http or https address with no user part, else null:
 * an agent wrote it, so no other scheme becomes a link, and `https://shown@other/` does not
 * lead to a host that the reader did not see first. */
export function webHref(url: string): string | null {
  if (!URL.canParse(url) || /\s/.test(url)) return null;
  const u = new URL(url);
  return /^https?:$/.test(u.protocol) && !u.username && !u.password
    ? u.href
    : null;
}
