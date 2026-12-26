/**
 * The page of a path as its folder route in `src/app`, never with an id: it
 * names a page in telemetry without putting a document or a project there.
 * `pagePattern.test.ts` reads `src/app` and fails when a page is missing here.
 */
const ROUTES = [
  "/",
  "/decisions",
  "/decisions/[id]",
  "/decisions/all",
  "/decisions/domains",
  "/decisions/new",
  "/decisions/unpinned",
  "/documents/[id]",
  "/projects",
  "/projects/[id]",
  "/projects/[id]/plans",
  "/projects/[id]/plans/work/[workOrder]",
  "/projects/new",
  "/prompts",
  "/review-quality",
  "/settings",
  "/systems",
  "/systems/[id]",
  "/systems/modules",
  "/systems/repos",
  "/systems/repos/[repoId]/documents/[docId]",
]
  .map((route) => ({ route, parts: segments(route) }))
  // A fixed segment wins over an id segment: `/decisions/new` before `/decisions/[id]`.
  .sort((a, b) => dynamic(a.parts) - dynamic(b.parts));

function segments(path: string): string[] {
  return path.split(/[?#]/)[0].split("/").filter(Boolean);
}

function dynamic(parts: string[]): number {
  return parts.filter((p) => p.startsWith("[")).length;
}

export function pagePattern(path: string): string {
  const parts = segments(path);
  const hit = ROUTES.find(
    (r) =>
      r.parts.length === parts.length &&
      r.parts.every((p, i) => p.startsWith("[") || p === parts[i]),
  );
  return hit ? hit.route : "other";
}
