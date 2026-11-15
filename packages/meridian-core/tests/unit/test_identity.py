"""The operator identity: the one Actor Meridian attests with (DEC-0004 rule 6)."""

from meridian.application.identity import OPERATOR_ID, engine, operator


def test_operator_is_the_human_operator() -> None:
    assert operator().as_str() == "human:ianynchen"
    assert OPERATOR_ID == "ianynchen"


def test_engine_is_meridian_itself() -> None:
    """The actor Meridian's own code records a completed review with (spec §6)."""
    assert engine().as_str() == "engine:meridian"
