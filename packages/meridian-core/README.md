# meridian-core

Meridian's **domain** and **application** layers (ARCHITECTURE §6): the pure
document model and the services that gate it. No database driver, no web
framework, no embedded module internals.

This distribution contributes `meridian.domain` and `meridian.application` to
the `meridian` namespace package; adapters live in `meridian-store`,
`meridian-integrations`, `meridian-router` and `meridian-cli`.

Scaffold only — the document model, gates and the `Actor` factory
(`meridian.application.identity`, the single attestation site of P-5) are not
implemented yet.
