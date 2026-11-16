"""The guard every fixture that reads `MERIDIAN_TEST_DSN` calls (DEC-0015)."""

from psycopg.conninfo import conninfo_to_dict


def require_test_dsn(dsn: str) -> str:
    """Return `dsn`, or raise `RuntimeError` when its database name does not end in `_test`."""
    name = conninfo_to_dict(dsn).get("dbname") or ""
    if not name.endswith("_test"):
        raise RuntimeError(
            f"refusing to run tests on database {name!r}: its name must end in _test"
        )
    return dsn
