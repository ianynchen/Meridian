---

version: 1
slug: "src-app-projects-id-page-tsx"
primary_target: "src/app/projects/[id]/page.tsx"
related_targets: ["src/app/projects/page.tsx","src/app/page.tsx","src/app/projects/[id]/plans/page.tsx"]
---

# Project pages

Scope: the landing page (`/`), the projects list (`/projects`) and one project (`/projects/[id]`). Visitor mode: Operate.

The Plans page (`/projects/[id]/plans`, linked from the Plans step, the Plan column head and a plan's crumb) shows the components in build steps as a dependency map, the cycle row and "Before the work can start"; on a phone it is a list grouped by step.

Audience and job: the one technical owner, at a desk, who must see where each project is and what waits on them, then go to the document that needs them.

Content: a project is a root PRD and the documents under it (owner decision 2026-11-30, until Meridian has a project record). Stages: product brief, PRD, FRD, TDD, low-level TDDs (one for each component of the TDD), plans, work orders. Plans, work orders, Systems, Decisions and Entities have no data yet: each says "not built yet" and invents nothing.

The projects list (approved mock-up, owner, 2026-12-28): one read of `GET /projects`, where the server calculates the progress; groups by system, two filters, the stage line only for a project in progress. DESIGN.md, "Projects list", has the parts. The lines below on the list's reads and order are of the version before it.

The project page (same mock-up): one read of `GET /projects/{id}` and `GET /documents` together, each 10 seconds; the server gives the stages, the state, what waits and the work orders done. Under the stage line, the rows State, System, Depends on and Needed by hold the acts of the owner. DESIGN.md, "Facts of a project", has the parts. The lines below that say "not built yet" or "no control changes data" are of the version before it.

Constraints: web only, no server change; each page reads `GET /documents` and, for one project, each document in full (a marked shortcut). No control on these pages changes data except "New project".

Unresolved: the order of the projects list (proposed: those that wait on the owner first); a real project record; counts in the documents list in place of the full reads.

## Direction contract

THESIS: a project is a map, not a folder. The four documents are one chain, and after the TDD the work is one line for each component. The page refuses the category default of a document tree with status badges.

OWN-WORLD: a dark blue shell bar with the four parts of the product; a pale blue-tinted ground; white panels with hairline rules; the system sans face, ids in the monospace face. Four state colours with one meaning each: green ratified or done, amber in work, red waits on you, hatched grey not built yet; an empty ring for not started.

STORY: the owner sees at once which project and which document waits on them, understands how far each project is, and opens that document.

FIRST VIEWPORT: the shell bar; the project name at the left and the count that waits on the owner at the right; under it the chain of four nodes on one line (brief, PRD, FRD, TDD), each with its document and state; then the panel "one line of work for each component" as a table: component, low-level TDD, plan, work orders. The primary action is the link to a document that waits.

FORM: the project as a map (a chain, then a component table); position 5 of 7 on the ordered list, the dealt lead; seed:485243bf4fc19932. Signature move: the stage line, a line of state dots, full size on the project page and small in each row of the projects list.

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance
