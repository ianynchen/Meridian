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

Content: a project is a root PRD and the documents under it (owner decision 2026-11-30), with what a person decided about it: its system, the projects that it needs, and its mark (done or stopped). Stages: product brief, PRD, FRD, TDD, low-level TDDs (one for each component of the TDD), plans, work orders. Each number comes from the server; a stage with no document says "not started".

The projects list (approved mock-up, owner, 2026-12-28): one read of `GET /projects`, where the server calculates the progress; groups by system, two filters, the stage line only for a project in progress. DESIGN.md, "Projects list", has the parts.

The project page (same mock-up): one read of `GET /projects/{id}` and `GET /documents` together, each 10 seconds; the server gives the stages, the state, what waits and the work orders done. Under the stage line, the rows State, System, Depends on and Needed by hold the acts of the owner. DESIGN.md, "Facts of a project", has the parts. What waits on the owner, and each count of it, comes only from `GET /projects/{id}`; the PRD and the TDD are read in full for the brief and the components. The Plans page has the same head. A marked project waits for nobody on each page.

Constraints: the server calculates the progress, the browser shows it. The controls that change data: "New project"; on the project page the mark, the system and the dependencies; on the Plans page the acts of the integration plan and of the work queue.

Unresolved: the brief and the components in the project's answer, in place of the full reads of the PRD and the TDD.

## Direction contract

THESIS: a project is a map, not a folder. The four documents are one chain, and after the TDD the work is one line for each component. The page refuses the category default of a document tree with status badges.

OWN-WORLD: a dark blue shell bar with the four parts of the product; a pale blue-tinted ground; white panels with hairline rules; the system sans face, ids in the monospace face. Four state colours with one meaning each: green ratified or done, amber in work, red waits on you; an empty ring for not started.

STORY: the owner sees at once which project and which document waits on them, understands how far each project is, and opens that document.

FIRST VIEWPORT: the shell bar; the project name at the left and the count that waits on the owner at the right; under it the chain of four nodes on one line (brief, PRD, FRD, TDD), each with its document and state; then the panel "one line of work for each component" as a table: component, low-level TDD, plan, work orders. The primary action is the link to a document that waits.

FORM: the project as a map (a chain, then a component table); position 5 of 7 on the ordered list, the dealt lead; seed:485243bf4fc19932. Signature move: the stage line, a line of state dots, full size on the project page and small in each row of the projects list.

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance
