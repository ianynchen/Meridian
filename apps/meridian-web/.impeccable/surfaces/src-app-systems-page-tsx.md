---

version: 1
slug: "src-app-systems-page-tsx"
primary_target: "src/app/systems/page.tsx"
related_targets: ["src/app/systems/[id]/page.tsx","src/app/systems/modules/page.tsx","src/app/systems/repos/page.tsx","src/app/systems/repos/[repoId]/documents/[docId]/page.tsx"]
---

# System pages

Scope: the three views of Systems: the systems list (`/systems`), Modules (`/systems/modules`) and Repos (`/systems/repos`); one system (`/systems/[id]`); one architecture document (`/systems/repos/[repoId]/documents/[docId]`). Visitor mode: Operate (the document page: Read).

Audience and job: the one technical owner, at a desk. On the list: see each system and its modules, and open one. On a system: choose its modules (add, remove) and keep its issues link right. On Modules: confirm, edit, add, link or retire the modules that the scan found, and give a repo to a planned module. On Repos: keep the repos and their check commands right, see which repo is behind main or failed, and start a scan. On a document: read a long Sextant document (Markdown with Mermaid diagrams) and export it.

Content: a repo belongs to no system (URL, branch, issues link). Each repo has its main commit now, its last scan (commit, Sextant version, when) and a state. A scan finds the modules of a repo (a service or a library); a person confirms them. A system is a list of modules that a person chooses; a module can be in more than one system. A ratified TDD plans a new system and new modules (MERIDIAN-229): they show the word "planned", wait for the person to confirm the system and to give each module its repo, and a scan joins a planned module with its code only in a repo that is one module. The page of a ratified TDD has a line about its planned entries. Documents are Sextant's Markdown, newest scan only. Specs: docs/superpowers/specs/2026-12-07-systems-design.md (MERIDIAN-139), the systems model (MERIDIAN-219).

Constraints: Scan is manual; opening a page never starts a scan. No token is ever shown. Text from scanned code is never rendered as HTML.

Unresolved: none for the mockups.

## Direction contract

THESIS: a system is a short list of modules that the owner chose; a repo has one question: is what Meridian knows about its code current? The pages refuse a dashboard of cards and metrics.

OWN-WORLD: Meridian's world unchanged: the dark blue shell bar, the pale ground, white panels with hairline rules, the system sans, commits and ids in the monospace face. States: green current, amber scanning or queued, red needs a scan or failed or cannot read main (each waits on the owner), the outlined tag for never scanned; each tag has its words and a muted reason under it. A module's kind (service, library) is plain text, never a state tag.

STORY: the owner sees which repos are behind and why, presses Scan in Repos and confirms the list in place, confirms the modules that the scan found in Modules, adds them to a system, and later opens a document to read it.

FIRST VIEWPORT: each view: the head "Systems" with its one solid control ("Add a system"; "Scan" in Repos), the view links, a lead, then its list or table. One system: crumb, the name at the left and the one solid "Add modules" at the right; the issues link, Edit and Delete as one line of facts; the in-page form or question when asked; then the Modules table: module, kind, repo, also in, Remove.

FORM: an extension of the Projects and Plans pages (the work queue's in-page confirmation, the stacked table on a phone, the Settings form rows); no roll. seed: none (pinned) "make sure the experience, look and feel are aligned with Meridian" (owner, 2026-12-07).

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance
