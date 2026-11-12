# Changelog

All notable changes to `meridian-core` are documented here. Format follows
[Keep a Changelog](https://keepachangelog.com/); versioning follows
[SemVer](https://semver.org/).

## [Unreleased]

### Added

- Decision ingestion (0.2.0): `meridian.application.ingestion` (mapping, plan,
  runner: record, link, verify, embed), `meridian.application.identity` (the one
  `Actor` construction site, `operator()`), `run_lint` beside `lint_corpus`, and the
  `EmbedderError` port type. Depends on `binnacle-core`. Spec:
  `docs/components/decision-ingestion.md`.
- Initial package scaffold: the `meridian.domain` and `meridian.application`
  namespace packages (ARCHITECTURE §6), with ruff, mypy strict, import-linter
  and pytest wired per-package.
- ARCHITECTURE §3's architecture tests, under `tests/architecture/`: the
  import-linter contract set (layers, domain purity, driver-free application,
  embedded modules via client only), the single-attestation-site check
  (P-5/DEC-0004 rule 6), the schema-boundary check (DEC-0004 rule 1) and the
  TypeScript dependency audits (DEC-0006, DEC-0009 rule 2).
