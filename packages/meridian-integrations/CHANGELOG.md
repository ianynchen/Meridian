# Changelog

All notable changes to `meridian-integrations` are documented here. Format
follows [Keep a Changelog](https://keepachangelog.com/); versioning follows
[SemVer](https://semver.org/).

## [Unreleased]

### Added

- The bge-m3 embedder adapter (0.2.0): `SentenceTransformerEmbedder` (`BAAI/bge-m3`, pinned
  revision, 1024 numbers per vector, CPU), satisfying `binnacle_core.Embedder` by shape.
  The library is the optional extra `embeddings` (`sentence-transformers==6.2.0`); a
  missing extra raises `EmbedderError` naming `uv sync --all-packages --extra embeddings`.
- Initial package scaffold: the `meridian.adapters.integrations` namespace
  package and the `IssueTracker` Protocol of ARCHITECTURE §5.5. No adapter
  implementations, no Tradewind or Sextant client.
