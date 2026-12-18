"""The single place Meridian constructs an `Actor` (P-5, DEC-0004 rule 6).

The embedded modules trust the `Actor` they are handed, so exactly one module
builds it: `tests/architecture/test_attestation_site.py` fails on a second
construction site.
"""

from typing import Final

from binnacle_core import Actor

#: The operator's id. Meridian is a single-operator system today.
OPERATOR_ID: Final = "ianynchen"

#: Meridian's own id as an actor: the code that records a completed review (spec §6).
ENGINE_ID: Final = "meridian"


def operator(actor_id: str | None = None) -> Actor:
    """Return the attesting actor for the human operator.

    `actor_id` is the configured `human:<id>` string. `None` keeps the default,
    `human:ianynchen`. Any other kind, or an empty id, raises `ValueError`.
    """
    if actor_id is None:
        return Actor("human", OPERATOR_ID)
    kind, sep, id_ = actor_id.partition(":")
    if kind != "human" or not sep or not id_:
        raise ValueError(f"operator must be configured as 'human:<id>', got {actor_id!r}")
    return Actor("human", id_)


def agent() -> Actor:
    """Return Meridian's agent actor: `agent:meridian`.

    The actor the agent runs are attributed to. Takes no input and cannot fail.
    """
    return Actor("agent", "meridian")


def coder() -> Actor:
    """Return the coding agent's actor: `agent:coder`, the author of a design gap that a
    coding run raises on its low-level TDD."""
    return Actor("agent", "coder")


def engine() -> Actor:
    """Return Meridian's own actor: `engine:meridian`.

    The only actor `complete_review` accepts: Meridian's code records a review
    complete after the agent call returns, so neither the agent nor the operator
    can. Takes no input and cannot fail.
    """
    return Actor("engine", ENGINE_ID)


def require_human(actor: Actor, act: str) -> None:
    """Raise `ValueError` unless `actor` is a human with a name."""
    if actor.kind != "human":
        raise ValueError(f"only a human can {act}; got {actor.as_str()}")
    if not actor.id.strip():
        raise ValueError(f"cannot {act}: {actor.as_str()!r} names no one")
