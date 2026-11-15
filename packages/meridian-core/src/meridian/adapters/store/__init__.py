"""Postgres adapter for the `meridian` schema (ARCHITECTURE §4, document-storage §3).

Owns Meridian's own schema and nothing else: Binnacle and Portolan migrate
theirs separately (DEC-0004 rules 1 and 5). Every schema reference goes through
`sql.Identifier(schema_name)`, so one adapter serves 'meridian' in production and
a scratch schema per test.
"""

from meridian.adapters.store.store import MeridianStore

__all__ = ["MeridianStore"]
