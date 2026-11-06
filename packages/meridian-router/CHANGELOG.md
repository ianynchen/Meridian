# Changelog

All notable changes to `meridian-router` are documented here. Format follows
[Keep a Changelog](https://keepachangelog.com/); versioning follows
[SemVer](https://semver.org/).

## [Unreleased]

### Added

- Initial package scaffold: `make_app()`, a FastAPI application factory with a
  single `GET /health` endpoint. No REST surface, no MCP surface, no
  `binnacle-router` mount.
