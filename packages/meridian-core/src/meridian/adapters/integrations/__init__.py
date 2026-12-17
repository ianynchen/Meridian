"""Meridian's outward adapters (ARCHITECTURE §6).

Tradewind (every LLM and agent call), Sextant (ACTUAL architecture), the
embedder, and the ticket systems: one entry for each in `ticket_systems`, with its
adapters (`plane`, `github` and `github_pulls`, with `http` for their calls) behind
the ports `IssueTracker` and `CodeHost` of the application layer.
"""
