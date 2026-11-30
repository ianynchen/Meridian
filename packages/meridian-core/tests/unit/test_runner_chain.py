"""The chain of classes that makes `DraftRunner`: `_Sessions` declares the runner's state and
`DraftRunner.__init__` sets it. No type check compares the two."""

from typing import cast

from meridian.application.assistants.engine import AgentEngine
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.sessions import _Sessions
from meridian.application.authoring.service import AuthoringService
from meridian.application.docmodel import load_declaration


def test_the_runner_sets_each_attribute_that_the_chain_declares() -> None:
    runner = DraftRunner(cast(AuthoringService, None), load_declaration(), cast(AgentEngine, None))

    assert set(vars(runner)) == set(_Sessions.__annotations__)
