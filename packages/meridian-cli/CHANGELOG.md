# Changelog

All notable changes to `meridian-cli` are documented here. Format follows
[Keep a Changelog](https://keepachangelog.com/); versioning follows
[SemVer](https://semver.org/).

## [Unreleased]

### Added

- Initial package scaffold: the `meridian` entry point with `--version` and a
  `lint` subcommand placeholder. The placeholder exits non-zero rather than
  reporting success, so it cannot be mistaken for a passing gate (P-1).
