# Changelog

All notable changes to `meridian-core` are documented here. Format follows
[Keep a Changelog](https://keepachangelog.com/); versioning follows
[SemVer](https://semver.org/).

## [Unreleased]

## [0.7.0] - 2026-12-07

The changes of this version are in the CHANGELOG at the top of the repository.

## [0.5.0] - 2026-12-06

The changes of this version are in the CHANGELOG at the top of the repository.

## [0.4.0] - 2026-12-06

The changes of this version are in the CHANGELOG at the top of the repository.

### Fixed

- `field-newline`: a list entry or a shape value that holds a newline is a finding, and
  `describe_checks` states the one-line rules (the web's edit boxes are line-based).
- A non-string `covers` tag value is a `field-type` finding, not a `TypeError`.
- `describe_checks` states the cross-document stem rule (`ref-stem-mismatch` was enforced
  but never listed for a dotted ref).
- Door findings on saves, accepts and add-item are differenced against the base
  (`_new_door_findings`), so a normalization-rule change cannot wedge the operator's work
  on blocks nobody touched; an agent proposal still meets the full door and repairs in its
  loop.
- Migration `0014-thread-order`: `thread.created_at` takes `clock_timestamp()`, so items
  raised in one write keep their order (as `0004` did for `thread_message`).

### Added

- Document storage: `meridian.domain.authoring` (normalisation, content model, change
  lists), `meridian.adapters.store` (`MeridianStore`, yoyo migration `0001-authoring`),
  `meridian.application.authoring` (`AuthoringService`, rendering) and the declaration
  freeze test (`tests/unit/test_declaration_freeze.py`).

- The document-model declaration (FR-1.16, DEC-0008 step 2):
  `meridian.domain.docmodel` (frozen strict pydantic models, id patterns, the
  content model with narrative blocks and review items) and
  `meridian.application.docmodel` (strict loader with dotted-path errors,
  `v1.yaml` as package data, `check_document`/`describe_checks`,
  `empty_content`/`render_template`, `output_schema` in the LLM vendors' strict
  subset, `format_instructions`).
- `meridian.adapters.store` and `meridian.adapters.integrations`, absorbed from
  the retired `meridian-store` (0.1.0) and `meridian-integrations` (0.2.0)
  distributions (their changelogs live in git history); the `embeddings` extra
  moves here.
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
