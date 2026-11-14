"""The adapter's reason to exist is that it may hold the driver.

ARCHITECTURE §3 forbids `psycopg` and `yoyo` above this layer, so those
contracts only mean something if the packages are genuinely present and
genuinely reachable from here. This asserts both, and so would fail if a
dependency were dropped from `pyproject.toml` while the contracts stayed.
"""

import meridian.adapters.store


def test_the_store_package_imports() -> None:
    assert meridian.adapters.store.__name__ == "meridian.adapters.store"


def test_the_declared_driver_and_migration_tool_are_importable() -> None:
    import psycopg
    import yoyo

    assert psycopg.__version__.startswith("3.")
    assert yoyo is not None
