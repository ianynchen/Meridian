"""The two layers ARCHITECTURE §3 names must exist as importable packages.

This is the scaffold's smoke test: the layering contract, the attestation-site
test and the isort first-party setting all address `meridian.domain` and
`meridian.application` by name, so a rename or a broken namespace-package
install would silently turn those checks into no-ops. Importing both here makes
that failure loud.
"""

import meridian.application
import meridian.domain


def test_domain_and_application_are_distinct_importable_packages() -> None:
    assert meridian.domain.__name__ == "meridian.domain"
    assert meridian.application.__name__ == "meridian.application"


def test_meridian_is_a_namespace_package_shared_by_every_distribution() -> None:
    """No `meridian/__init__.py`: a regular package here would shadow the
    adapter distributions' `meridian.adapters.*` portions instead of merging
    with them, and the layers contract would lose its top layer."""
    assert not hasattr(meridian, "__file__") or meridian.__file__ is None
