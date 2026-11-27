/** The page's note on an unfinished Ratify (owner ruling R1): the API's notice, and a
 * retry action when the decisions run can start again. */
export function decisionsNote(
  notice: string | null,
  canRecord: boolean,
): { text: string; retryLabel: string | null } | null {
  if (notice === null) return null;
  return {
    text: notice,
    retryLabel: canRecord ? "Retry recording the decisions" : null,
  };
}
