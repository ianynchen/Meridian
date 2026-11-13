"""The single place Meridian constructs an `Actor` (P-5, DEC-0004 rule 6).

The embedded modules trust the `Actor` they are handed, so exactly one module
builds it: `tests/architecture/test_attestation_site.py` fails on a second
construction site.
"""

from typing import Final

from binnacle_core import Actor

#: The operator's id. Meridian is a single-operator system today.
OPERATOR_ID: Final = "ianynchen"


def operator() -> Actor:
    """Return the attesting actor for the human operator: `human:ianynchen`.

    Takes no input and cannot fail; each call returns an equal, immutable value.
    """
    return Actor("human", OPERATOR_ID)
