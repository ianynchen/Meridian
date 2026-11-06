"""Meridian's domain layer: the pure document model.

Documents, blocks, structured parts, deltas and findings live here
(ARCHITECTURE §3). The layer imports no driver, no web framework and no
embedded module — a rule enforced by the "domain is pure" import-linter
contract rather than by convention.

Scaffold: empty. The model lands with the document-model declaration
(FR-1.16, DEC-0008 step 2).
"""

__all__: list[str] = []
