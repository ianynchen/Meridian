# Changelog

All notable changes to `meridian-web` are documented here. Format follows
[Keep a Changelog](https://keepachangelog.com/); versioning follows
[SemVer](https://semver.org/).

## [Unreleased]

## [0.9.0] - 2026-12-08

The changes of this version are in the CHANGELOG at the top of the repository.

## [0.8.0] - 2026-12-07

The changes of this version are in the CHANGELOG at the top of the repository.

## [0.7.0] - 2026-12-07

The changes of this version are in the CHANGELOG at the top of the repository.

## [0.6.0] - 2026-12-06

The changes of this version are in the CHANGELOG at the top of the repository.

## [0.5.0] - 2026-12-06

The changes of this version are in the CHANGELOG at the top of the repository.

## [0.4.0] - 2026-12-06

The changes of this version are in the CHANGELOG at the top of the repository.

## [0.3.0] - 2026-12-01

The changes of this version are in the CHANGELOG at the top of the repository.

### Fixed

- The document-level suggestion's Accept and Reject disable while a block edit is open,
  like every other action (DEC-0020).

### Changed

- On the document page, the Edit and Comment buttons of a block always show their border (they
  showed it only under the pointer), and a field's name shows as a label: "Owns data" for
  `owns_data`, "Choice" for `choice`. The stored names do not change.
- The app starts from projects: a landing page (Projects, Systems, Decisions, Entities), the
  projects list at `/projects`, a project page at `/projects/[id]` (a map: the chain to the TDD,
  then one row for each component), and the new-project form at `/projects/new` (was
  `/documents/new`). A site header is on each page, and a document page shows "Projects /
  <project> / <type>". The stylesheet has a dark shell and four state colours. See the root
  changelog.
- Version 0.2.0 (owner confirmed, 2026-11-30): the reading layout and the one Send button.
- An open item has one **Send** button under its reply, in place of **Send reply** and **Answer
  and suggest the edit**. A check box, **Suggest edit from this answer**, is on by default: with
  it, Send also starts the agent's run that suggests the edit; without it, Send saves only the
  reply. The reply box is a text area.
- The portal has a reading layout (MERIDIAN-110, `src/app/globals.css`): see the root changelog.
- `blockText` and the open-item grouping moved from the document page into `src/lib`
  (`blockText.ts`, `itemGroups.ts`), where they are unit-tested.

### Added

- Initial package scaffold: a Next.js App Router application with one page
  that reads `GET /health` from `meridian-router` through a generated-client
  **placeholder** module (`src/lib/generated/client.ts`), plus Biome, `tsc` and
  Vitest wired. No database driver and no embedded module (DEC-0009 rule 2),
  and no application logic.
