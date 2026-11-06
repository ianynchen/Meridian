# Changelog

All notable changes to `meridian-ui` are documented here. Format follows
[Keep a Changelog](https://keepachangelog.com/); versioning follows
[SemVer](https://semver.org/).

## [Unreleased]

### Added

- Initial package scaffold: a Vite **library** build emitting types, with
  React, TypeScript, Biome and Vitest wired and one placeholder component
  proving the toolchain works end to end. React and `react-dom` are the only
  dependencies; no router and no app shell (DEC-0006), and no editor
  (BlockNote) or design system (Mantine) yet — those arrive with the real UI.
