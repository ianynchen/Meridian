"""Postgres adapter for the `meridian` schema (ARCHITECTURE §4).

Owns Meridian's own schema and nothing else: Binnacle and Portolan migrate
theirs separately (DEC-0004 rules 1 and 5), and the connection pool is created
by Meridian and handed in rather than opened here (DEC-0004 rule 4).

Scaffold: empty. The schema, its yoyo set and the store port's implementation
land with the first persisted document.
"""

__all__: list[str] = []
