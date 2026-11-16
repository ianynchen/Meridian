"""The operator identity: the one Actor Meridian attests with (DEC-0004 rule 6)."""

import pytest
from binnacle_core import Actor

from meridian.application.identity import OPERATOR_ID, agent, engine, operator


def test_operator_is_the_human_operator() -> None:
    assert operator().as_str() == "human:ianynchen"
    assert OPERATOR_ID == "ianynchen"


def test_engine_is_meridian_itself() -> None:
    """The actor Meridian's own code records a completed review with (spec §6)."""
    assert engine().as_str() == "engine:meridian"


def test_operator_from_configuration() -> None:
    """A configured `human:<id>` string becomes the operator actor."""
    assert operator("human:alice") == Actor("human", "alice")


def test_operator_without_configuration_keeps_the_default() -> None:
    assert operator() == Actor("human", OPERATOR_ID)


def test_operator_rejects_a_non_human_configuration() -> None:
    with pytest.raises(ValueError):
        operator("agent:x")


def test_operator_rejects_an_empty_id() -> None:
    with pytest.raises(ValueError):
        operator("human:")


def test_agent_is_meridian_as_an_agent() -> None:
    assert agent().as_str() == "agent:meridian"
