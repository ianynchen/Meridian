# Changelog

All notable changes to `meridian-web` are documented here. Format follows
[Keep a Changelog](https://keepachangelog.com/); versioning follows
[SemVer](https://semver.org/).

## [Unreleased]

### Fixed

- The document-level suggestion's Accept and Reject disable while a block edit is open,
  like every other action (DEC-0020).

### Changed

- `blockText` and the open-item grouping moved from the document page into `src/lib`
  (`blockText.ts`, `itemGroups.ts`), where they are unit-tested.

### Added

- Initial package scaffold: a Next.js App Router application with one page
  that reads `GET /health` from `meridian-router` through a generated-client
  **placeholder** module (`src/lib/generated/client.ts`), plus Biome, `tsc` and
  Vitest wired. No database driver and no embedded module (DEC-0009 rule 2),
  and no application logic.
