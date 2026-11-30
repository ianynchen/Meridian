// The owner brief (owner-brief.md, MERIDIAN-89): a reading aid at the top of the page.

/** The lines the page shows above the owner brief (owner-brief §3.5): that it is from an
 * older revision than `latestSeq`, and that a new one is being written (`pending`). */
export function ownerBriefNotes(
  briefSeq: number | null,
  latestSeq: number | null,
  pending: boolean,
): string[] {
  const notes: string[] = [];
  if (briefSeq !== null && latestSeq !== null && briefSeq !== latestSeq)
    notes.push(
      `This brief is from revision ${briefSeq}. The document is now at revision ${latestSeq}; the next review makes a new brief.`,
    );
  if (pending) notes.push("A new brief is being written.");
  return notes;
}
