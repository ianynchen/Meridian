# meridian-store

The Postgres adapter for Meridian's own `meridian` schema (ARCHITECTURE §4),
and the yoyo migration set that creates it. One schema only: Binnacle and
Portolan migrate their own (DEC-0004 rules 1 and 5), and the pool is owned by
Meridian and passed in (DEC-0004 rule 4).

Scaffold only — **no schema and no migrations yet**. `psycopg` and `yoyo` are
declared so the dependency and the import-linter contracts that forbid them
above this layer are real rather than hypothetical.
