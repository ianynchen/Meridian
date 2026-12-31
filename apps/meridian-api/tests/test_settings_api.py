"""GET and PUT /settings over a settings port (a fake here)."""

from typing import Any

import httpx
import pytest
from conftest import PORTAL

from meridian.adapters.api import AppDeps, make_app
from meridian.adapters.api.settings import (
    DevelopmentBody,
    LayerBody,
    LimitsBody,
    SettingsConflict,
    SettingsIn,
    SettingsOut,
    SettingsRefused,
    SwitchesBody,
)

SWITCHES = SwitchesBody(
    web_lookups=True,
    research_skip="ask",
    consistency_pass=True,
    rating_pass=False,
    explain_pass=False,
    completeness_pass=True,
    examples_pass=True,
    owner_brief_pass=False,
    appraisal=True,
    delete_transcripts=False,
    improve_start="manual",
    improve_after=10,
    improve_rounds=12,
)
OUT = SettingsOut(
    version="abc123",
    agents=SWITCHES,
    shared_limits=LimitsBody(tool_calls=40, time_cap_seconds="none"),
    profiles=[],
    types={"writer": LayerBody(profile="opus", limits=LimitsBody())},
    verb_types={"draft": "drafter"},
    verbs={"default": LayerBody()},
    sources=[],
    scratch_dir="~/meridian-scratch",
    development=DevelopmentBody(
        swift_temp_folder=False, app_tests_outside_sandbox=False, local_services=False
    ),
    operator="owner",
    portal_origin=PORTAL,
    in_effect={},
)
READ_ONLY = {"operator", "portal_origin", "in_effect", "verb_types"}


class FakePort:
    def __init__(self, raises: Exception | None = None) -> None:
        self.got: list[SettingsIn] = []
        self.raises = raises

    async def read(self) -> SettingsOut:
        return OUT

    async def save(self, edits: SettingsIn) -> SettingsOut:
        if self.raises:
            raise self.raises
        self.got.append(edits)
        return OUT


def client(port: FakePort | None) -> httpx.AsyncClient:
    app = make_app(AppDeps(None, None, None, None, PORTAL, None, settings=port))  # type: ignore[arg-type]
    return httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test")


def edits() -> dict[str, Any]:
    return OUT.model_dump(exclude=READ_ONLY)


async def test_get_settings_returns_what_the_port_reads() -> None:
    async with client(FakePort()) as c:
        response = await c.get("/settings")
    assert response.status_code == 200
    assert response.json() == OUT.model_dump()


async def test_put_sends_the_edits_to_the_port() -> None:
    port = FakePort()
    async with client(port) as c:
        response = await c.put("/settings", json=edits())
    assert response.status_code == 200
    assert port.got[0].version == "abc123"
    assert port.got[0].agents.web_lookups is True


async def test_put_sends_the_switches_of_development_to_the_port() -> None:
    port = FakePort()
    async with client(port) as c:
        body = edits()
        body["development"] = {"swift_temp_folder": False, "app_tests_outside_sandbox": True}
        response = await c.put("/settings", json=body)
    assert response.status_code == 200
    assert port.got[0].development == DevelopmentBody(
        swift_temp_folder=False, app_tests_outside_sandbox=True
    )


# A client from before the app tests: None says "not sent", so the save changes nothing there.
async def test_put_with_only_the_swift_switch_does_not_name_the_app_tests() -> None:
    port = FakePort()
    body = edits()
    body["development"] = {"swift_temp_folder": True}
    async with client(port) as c:
        response = await c.put("/settings", json=body)
    assert response.status_code == 200
    assert port.got[0].development is not None
    assert port.got[0].development.app_tests_outside_sandbox is None


async def test_put_sends_the_services_switch_and_without_it_names_nothing() -> None:
    port = FakePort()
    async with client(port) as c:
        body = edits()
        body["development"] = {"swift_temp_folder": True, "local_services": True}
        assert (await c.put("/settings", json=body)).status_code == 200
        body["development"] = {"swift_temp_folder": True}
        assert (await c.put("/settings", json=body)).status_code == 200
    assert [e.development.local_services for e in port.got if e.development] == [True, None]


@pytest.mark.parametrize("value", ["yes", "true", 1])
async def test_put_takes_only_true_or_false_for_the_services(value: object) -> None:
    port = FakePort()
    body = edits()
    body["development"] = {"swift_temp_folder": True, "local_services": value}
    async with client(port) as c:
        response = await c.put("/settings", json=body)
    assert response.status_code == 422
    assert port.got == []


@pytest.mark.parametrize("value", ["yes", "true", 1])
async def test_put_takes_only_true_or_false_for_the_app_tests(value: object) -> None:
    port = FakePort()
    body = edits()
    body["development"] = {"swift_temp_folder": True, "app_tests_outside_sandbox": value}
    async with client(port) as c:
        response = await c.put("/settings", json=body)
    assert response.status_code == 422
    assert port.got == []


async def test_put_with_only_the_app_tests_is_a_422() -> None:
    port = FakePort()
    body = edits()
    body["development"] = {"app_tests_outside_sandbox": True}
    async with client(port) as c:
        response = await c.put("/settings", json=body)
    assert response.status_code == 422
    assert port.got == []


# A client from before the switch does not send the key: its save must go on.
async def test_put_with_no_development_key_is_accepted() -> None:
    port = FakePort()
    body = edits()
    del body["development"]
    async with client(port) as c:
        response = await c.put("/settings", json=body)
    assert response.status_code == 200
    assert port.got[0].development is None


@pytest.mark.parametrize("key", ["dsn", "operator", "portal_origin", "colour"])
async def test_put_that_names_a_read_only_key_is_a_400(key: str) -> None:
    port = FakePort()
    async with client(port) as c:
        response = await c.put("/settings", json={**edits(), key: "x"})
    assert response.status_code == 400
    assert key in response.json()["detail"]
    assert port.got == []


# A client that sends back the whole GET body learns that these keys are read-only.
@pytest.mark.parametrize("key", ["in_effect", "verb_types"])
async def test_put_that_sends_back_a_computed_key_says_it_is_read_only(key: str) -> None:
    async with client(FakePort()) as c:
        response = await c.put("/settings", json={**edits(), key: {}})
    assert response.status_code == 400
    assert response.json()["detail"] == f"{key} is read-only"


async def test_put_with_several_extra_keys_names_each() -> None:
    async with client(FakePort()) as c:
        response = await c.put("/settings", json={**edits(), "dsn": "x", "colour": "y"})
    assert "dsn" in response.json()["detail"]
    assert "colour" in response.json()["detail"]


async def test_a_conflict_is_a_409_with_its_text() -> None:
    async with client(FakePort(SettingsConflict())) as c:
        response = await c.put("/settings", json=edits())
    assert response.status_code == 409
    assert response.json()["detail"] == "meridian.toml changed since you opened the page"


async def test_a_refusal_is_a_400_with_its_message() -> None:
    message = "[agents] research_skip: one of ask, rule, assisted is required"
    async with client(FakePort(SettingsRefused(message))) as c:
        response = await c.put("/settings", json=edits())
    assert response.status_code == 400
    assert response.json()["detail"] == message


async def test_no_port_is_a_404() -> None:
    async with client(None) as c:
        response = await c.get("/settings")
    assert response.status_code == 404
    assert response.json()["detail"] == "Settings are not available in this process"
