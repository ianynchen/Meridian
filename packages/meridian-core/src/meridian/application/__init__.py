"""Meridian's application layer: gates, lints, authoring, planning, identity.

Depends on `meridian.domain` and on `binnacle_core`'s public client (ARCHITECTURE §3).
`meridian.application.identity` is the single place an `Actor` is constructed (P-5,
DEC-0004 rule 6). Holds identity, the decision lint, decision ingestion, authoring
(`meridian.application.authoring`) and the document-model loader and
generators (`meridian.application.docmodel`, FR-1.16).
"""

__all__: list[str] = []
