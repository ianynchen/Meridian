# Changelog

All notable changes to `meridian-cli` are documented here. Format follows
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

### Fixed

- `meridian serve --host localhost` (and `::1`) keeps the loopback Host allowlist; only a
  non-loopback `--host` opens it (DNS rebinding).

### Added

- `meridian docmodel show <type> (--template | --checks | --schema |
  --instructions) [--declaration-version N]`: print one generated artifact of
  the document-model declaration (FR-1.16). Exit 2 for an undeclared type or an
  absent version.
- `meridian decisions ingest` (0.2.0): `--registry`, `--dsn` (or `MERIDIAN_DSN`),
  `--dry-run`, `--json`. Exit 0 clean, 1 findings, 2 could not run (no DSN, the
  `embeddings` extra missing, the store unusable). Writes `decisions-counts.json` after a
  clean run. Depends on `binnacle-core`, `psycopg[binary,pool]==3.3.5` and
  `meridian-integrations`.
- Initial package scaffold: the `meridian` entry point with `--version` and a
  `lint` subcommand placeholder. The placeholder exits non-zero rather than
  reporting success, so it cannot be mistaken for a passing gate (P-1).

### Fixed

- `meridian decisions ingest`: a DSN that psycopg cannot parse is exit 2 with
  `cannot use the store (ProgrammingError): …`, not a traceback. The command now
  catches `psycopg.Error`, so every database error during a run ends this way.
