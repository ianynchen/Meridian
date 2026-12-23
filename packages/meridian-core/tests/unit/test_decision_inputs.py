"""The inputs of the decisions prompt (MERIDIAN-231)."""

from types import SimpleNamespace
from typing import cast
from uuid import uuid4

from binnacle_core import Decision, Ref
from test_decision_proposals import API, SCOPE, SYSTEM, TARGET, WORKER

from meridian.application.assistants.decision_inputs import (
    promoted_input,
    scope_input,
    target_ids,
)
from meridian.application.decisions.scopes import DocumentScope


def test_the_prompt_inputs() -> None:
    assert scope_input(None) is None
    assert scope_input(SCOPE) == {"system": "Shop", "modules": ["api", "worker"]}
    assert scope_input(DocumentScope(None, (API,))) == {"system": None, "modules": ["api"]}
    outside = str(uuid4())
    decision = SimpleNamespace(  # only the fields the function reads
        decision_id=TARGET,
        outcome="Use a queue.",
        refs=[
            Ref(role="subject", kind="module", identifier=str(WORKER.id)),
            Ref(role="subject", kind="module", identifier=outside),
            Ref(role="subject", kind="system", identifier=str(SYSTEM.id)),
        ],
    )
    decision = cast(Decision, decision)
    assert promoted_input([decision], SCOPE) == [
        {"id": str(TARGET), "decision": "Use a queue.", "applies_to": ["worker", "Shop"]}
    ]
    assert promoted_input([decision], None) == [
        {"id": str(TARGET), "decision": "Use a queue.", "applies_to": []}
    ]
    assert target_ids([decision]) == {TARGET}


def test_a_rule_for_everything_says_so_with_and_without_a_scope() -> None:
    rule = cast(
        Decision,
        SimpleNamespace(  # only the fields the function reads
            decision_id=TARGET,
            outcome="Use SRP.",
            refs=[
                Ref(role="subject", kind="everything", identifier="everything"),
                Ref(role="subject", kind="work", identifier="design"),
            ],
        ),
    )
    entry = {"id": str(TARGET), "decision": "Use SRP.", "applies_to": ["everything"]}
    assert promoted_input([rule], SCOPE) == [entry]
    assert promoted_input([rule], None) == [entry]
