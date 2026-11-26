import type { components } from "./generated/api";

export type EvidenceSummaryOut = components["schemas"]["EvidenceSummaryOut"];

/** The page's line about the latest review's evidence check (design-evidence §1.4). */
export function evidenceLine(s: EvidenceSummaryOut | null): string {
  if (s === null) return "";
  const at = s.commit
    ? ` at ${s.commit.slice(0, 7)}`
    : s.sources > 1
      ? ` in ${s.sources} sources`
      : "";
  const finding = s.findings === 1 ? "finding" : "findings";
  return (
    `Evidence checked${at} on ${s.checked_at.slice(0, 10)}: ${s.verified} verified, ` +
    `${s.current} current, ` +
    `${s.changed_true} changed and still true, ${s.findings} ${finding}`
  );
}
