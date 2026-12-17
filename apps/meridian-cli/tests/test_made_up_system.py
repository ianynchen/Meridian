"""One entry is all that a new ticket system needs (MERIDIAN-201), the half of `meridian.toml` and
of the pull requests: the made-up system Desk is put in the table, and nothing else is told about
it. The settings file, the services and the database are the real ones; only Desk's two adapters
are fakes. The half of the tickets is in
`packages/meridian-core/tests/integration/test_made_up_system.py`."""

import re
from contextlib import AsyncExitStack
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest
from test_serve import DEVELOPMENT, _config_text

from meridian.adapters.cli.config import ConfigError, load_config
from meridian.adapters.cli.serve import prepare
from meridian.adapters.integrations.ticket_systems import TICKET_SYSTEMS, TicketSystemEntry
from meridian.application.trackers import IssuesTarget, TrackerSettings

HOST = "desk.example"
PLACE = "acme/ops/orders"  # three parts


@dataclass
class DeskTracker:
    """Desk's ticket adapter: nothing calls it here."""

    settings: TrackerSettings
    target: IssuesTarget
    client: httpx.AsyncClient


@dataclass
class DeskPulls:
    """Desk's pull request adapter: nothing calls it here."""

    settings: TrackerSettings
    client: httpx.AsyncClient


DESK = TicketSystemEntry(
    kind="desk",
    api_url=lambda host: f"https://{host}/api",
    link=re.compile(r"^/(.+)/board/?$"),
    link_help="A Desk link looks like https://{host}/<team>/<group>/<list>/board",
    place_name=lambda place, number: f"Desk {place}",
    ticket_name=lambda place, number: f"{place}!{number}",
    tracker=DeskTracker,  # type: ignore[arg-type]
    code_host=DeskPulls,  # type: ignore[arg-type]
)


@pytest.fixture(autouse=True)
def desk(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(TICKET_SYSTEMS, "desk", DESK)


def _settings(dsn: str, tmp_path: Path, kind: str) -> Path:
    """A `meridian.toml` with one tracker of `kind` on Desk's host, and `[development]`."""
    token = tmp_path / "token"
    token.write_text("desk-token\n", encoding="utf-8")
    tracker = f'\n[[trackers]]\nhost = "{HOST}"\nkind = "{kind}"\ntoken_file = "{token}"\n'
    path = tmp_path / "meridian.toml"
    development = DEVELOPMENT.format(work=tmp_path / "work")
    path.write_text(_config_text(dsn, tmp_path) + development + tracker, encoding="utf-8")
    return path


async def test_a_made_up_system_works_from_its_entry_alone(
    test_dsn: str, scratch_schema: str, binnacle_schema: str, tmp_path: Path
) -> None:
    config = load_config(_settings(test_dsn, tmp_path, "desk"))
    async with AsyncExitStack() as stack:
        deps = await prepare(
            config, stack, schema_name=scratch_schema, binnacle_schema=binnacle_schema
        )
        assert deps.systems is not None and deps.tickets is not None
        link = f"https://{HOST}/{PLACE}/board"
        assert (await deps.systems.create_system("Shop", link)).issues_url == link
        with pytest.raises(ValueError, match="^A Desk link looks like https://desk.example/"):
            await deps.systems.create_system("Other", f"https://{HOST}/x")

        target = IssuesTarget(HOST, PLACE)
        tracker = deps.tickets._tracker_for(target)
        assert isinstance(tracker, DeskTracker) and tracker.target == target
        assert (tracker.settings.token, tracker.settings.api_url) == (
            "desk-token",
            "https://desk.example/api",
        )

        assert deps.development is not None
        pulls = deps.development._hosts.get(HOST)
        assert isinstance(pulls, DeskPulls) and pulls.settings is tracker.settings


def test_an_unknown_kind_names_the_made_up_one_too(tmp_path: Path) -> None:
    path = _settings("postgresql://localhost/meridian", tmp_path, "jira")
    with pytest.raises(ConfigError, match="kind: plane or github or desk is required$"):
        load_config(path)
