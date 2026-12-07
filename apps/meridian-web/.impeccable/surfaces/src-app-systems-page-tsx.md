---

version: 1
slug: "src-app-systems-page-tsx"
primary_target: "src/app/systems/page.tsx"
related_targets: ["src/app/systems/[id]/page.tsx","src/app/systems/[id]/documents/[docId]/page.tsx"]
---

# System pages

Scope: the systems list (`/systems`), one system (`/systems/[id]`) and one architecture document (`/systems/[id]/documents/[docId]`). Visitor mode: Operate (the document page: Read).

Audience and job: the one technical owner, at a desk. On the list: see which system needs a scan and open it. On a system: keep its repos and issues links right, see which repo is behind main or failed, and start a scan. On a document: read a long Sextant document (Markdown with Mermaid diagrams) and export it.

Content: a system is one or more repos (URL, branch, issues link, credential name). Each repo has its main commit now, its last scan (commit, Sextant version, when) and a state. Documents are Sextant's Markdown, newest scan only. Spec: docs/superpowers/specs/2026-12-07-systems-design.md (MERIDIAN-139).

Constraints: Scan is manual; opening a page never starts a scan. No token is ever shown. Text from scanned code is never rendered as HTML.

Unresolved: none for the mockups.

## Direction contract

THESIS: a system is a short list of repos with one question per repo: is what Meridian knows about its code current? The page refuses a dashboard of cards and metrics.

OWN-WORLD: Meridian's world unchanged: the dark blue shell bar, the pale ground, white panels with hairline rules, the system sans, commits and ids in the monospace face. States: green current, amber scanning or queued, red needs a scan or failed or cannot read main (each waits on the owner), the outlined tag for never scanned; each tag has its words and a muted reason under it.

STORY: the owner sees which repos are behind and why, presses Scan, confirms the list in place, and later opens a document to read it.

FIRST VIEWPORT: crumb, the system name at the left, the Sextant version and the one solid Scan button at the right; the issues link and credential as one line of facts; the in-page confirmation when asked; then the Repos table: repo (with its documents), main now, last scan, state, Edit/Remove.

FORM: an extension of the Projects and Plans pages (the work queue's in-page confirmation, the stacked table on a phone, the Settings form rows); no roll. seed: none (pinned) "make sure the experience, look and feel are aligned with Meridian" (owner, 2026-12-07).

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance
