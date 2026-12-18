"""The run rows of the documents are their own class, with no `AuthoringService`
(MERIDIAN-213)."""

import pytest
from test_store_runs import new_prd

from meridian.adapters.store import MeridianStore
from meridian.application.authoring import AuthoringService
from meridian.application.authoring.runs import RunRecords
from meridian.application.docmodel import load_declaration


async def test_the_run_records_work_with_no_authoring_service(
    meridian_store: MeridianStore,
) -> None:
    prd_id = await new_prd(AuthoringService(meridian_store, load_declaration()))
    runs = RunRecords(meridian_store)

    run = await runs.start_run(prd_id, "draft", None)

    assert (await runs.get_run(run.id)).state == "running"
    assert [r.id for r in await runs.running_runs()] == [run.id]
    failed = await runs.fail_run(run.id, "stopped", 0, None)
    assert failed.state == "failed"


async def test_a_new_service_refuses_an_unknown_verb_after_use_actions(
    meridian_store: MeridianStore,
) -> None:
    service = AuthoringService(meridian_store, load_declaration())
    prd_id = await new_prd(service)
    service.use_actions(lambda verb: False)

    with pytest.raises(ValueError, match="unknown action 'draft'"):
        await service.start_run(prd_id, "draft", None)


async def test_a_new_service_has_no_verb_check_before_use_actions(
    meridian_store: MeridianStore,
) -> None:
    service = AuthoringService(meridian_store, load_declaration())
    prd_id = await new_prd(service)

    run = await service.start_run(prd_id, "draft", None)

    assert run.state == "running"
