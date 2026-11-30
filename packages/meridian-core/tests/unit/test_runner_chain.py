"""The chain of classes that makes `DraftRunner`: its base classes declare the runner's state
and `DraftRunner.__init__` sets it. No type check compares the two."""

import inspect
from typing import cast

from meridian.application.assistants.engine import AgentEngine
from meridian.application.assistants.runner import DraftRunner
from meridian.application.authoring.service import AuthoringService
from meridian.application.docmodel import load_declaration


def test_the_runner_sets_each_attribute_that_the_chain_declares() -> None:
    runner = DraftRunner(cast(AuthoringService, None), load_declaration(), cast(AgentEngine, None))

    declared = {name for cls in DraftRunner.__mro__ for name in inspect.get_annotations(cls)}
    assert set(vars(runner)) == declared
