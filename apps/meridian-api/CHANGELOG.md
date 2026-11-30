# Changelog

All notable changes to `meridian-api` (named `meridian-router` before 2026-11-14) are documented here. Format follows
[Keep a Changelog](https://keepachangelog.com/); versioning follows
[SemVer](https://semver.org/).

## [Unreleased]

### Removed

- `GET /runs/{run_id}`: nothing called it — the document detail carries the run.

### Added

- Initial package scaffold: `make_app()`, a FastAPI application factory with a
  single `GET /health` endpoint. No REST surface, no MCP surface, no
  `binnacle-router` mount.
