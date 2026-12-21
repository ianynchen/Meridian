"""The texts and acts of a module on the Modules view (MERIDIAN-219): pure rules, no database."""

from dataclasses import replace
from datetime import datetime
from uuid import uuid4

import pytest

from meridian.application.ports import ModuleRow
from meridian.application.systems.model import check_module_name, check_module_path
from meridian.application.systems.modules import kind_why, module_acts, module_tag
from meridian.application.systems.repos import Tag

ROW = ModuleRow(
    id=uuid4(), repo_id=uuid4(), name="core", key="libs/core", path="libs/core",
    kind="library", kind_source="scan", scan_kind="library", inbound={}, state="proposed",
    proposed_system_id=None, seen_at=datetime(2026, 12, 3, 12).astimezone(),
)  # fmt: skip


@pytest.mark.parametrize(
    ("changes", "why"),
    [
        ({}, "from the scan: no inbound endpoint"),
        ({"inbound": None}, "from the scan: no inbound endpoint"),
        ({"inbound": {"rest": 1}}, "from the scan: 1 inbound endpoint (REST)"),
        (
            {"inbound": {"rest": 40, "grpc": 1, "kafka": 0}},
            "from the scan: 41 inbound endpoints (GRPC, REST)",
        ),
        # the `set by you` tag says who set it: the line says only what the scan says
        ({"kind": "service", "kind_source": "person"}, "the scan says library"),
        ({"kind_source": "person"}, ""),
        ({"kind_source": "person", "scan_kind": None}, ""),
        ({"kind": None, "kind_source": None}, "not known: scan the repo, or set it"),
    ],
)
def test_kind_why(changes: dict[str, object], why: str) -> None:
    assert kind_why(replace(ROW, **changes)) == why  # type: ignore[arg-type]


def test_tag_of_each_state() -> None:
    assert module_tag(ROW) == Tag("you", "confirm the module", "The scan found it on 3 Dec.")
    assert module_tag(replace(ROW, seen_at=None)) == Tag(
        "you", "confirm the module", "From the documents of an earlier scan."
    )
    assert module_tag(replace(ROW, seen_at=None, key=None)) == Tag(
        "you", "confirm the module", "Its repo was never scanned."
    )
    assert module_tag(replace(ROW, state="confirmed")) == Tag("ok", "found in the last scan")
    assert module_tag(replace(ROW, state="confirmed", key=None)) == Tag("none", "not scanned")
    assert module_tag(replace(ROW, state="not_found")) == Tag(
        "you", "not found in the last scan", "Link it to a module, or retire it."
    )


def test_acts_of_each_state() -> None:
    assert module_acts(ROW) == ("edit", "confirm", "ignore")
    assert module_acts(replace(ROW, state="confirmed")) == ("edit", "retire")
    assert module_acts(replace(ROW, state="confirmed", key=None)) == ("edit", "retire")
    assert module_acts(replace(ROW, state="not_found")) == ("link", "retire")
    assert module_acts(replace(ROW, state="retired")) == ()


def test_module_name_and_path() -> None:
    assert check_module_name("  core ") == "core"
    assert check_module_name("x" * 80) == "x" * 80
    for bad in ("", " ", "a\nb", "x" * 81):
        with pytest.raises(ValueError):
            check_module_name(bad)
    assert check_module_path(" apps/web ") == "apps/web"
    assert check_module_path("") == ""
    for bad in ("/apps", "..", "../x", "apps/../../x", "a\nb"):
        with pytest.raises(ValueError, match="^A path stays inside the repo$"):
            check_module_path(bad)


PLAN = replace(ROW, repo_id=None, key=None, path="", planned_by=uuid4(), seen_at=None)


def test_the_tag_of_a_plan_row() -> None:
    assert module_tag(PLAN) == Tag(
        "you", "confirm the planned module", "A ratified TDD designs it."
    )


def test_the_tag_and_acts_of_a_planned_module() -> None:
    planned = replace(PLAN, state="planned", kind=None, kind_source=None, scan_kind=None)
    assert module_tag(planned) == Tag(
        "none", "planned", "No code yet. After a scan finds its code, link the two."
    )
    assert kind_why(planned) == "not known: scan the repo, or set it"
    assert module_acts(replace(planned, repo_id=uuid4())) == ("edit", "link", "retire")


def test_a_plan_row_with_no_repo_has_the_act_give_repo() -> None:
    assert module_acts(PLAN) == ("give_repo", "edit", "confirm", "ignore")
    assert module_acts(replace(PLAN, state="planned")) == ("give_repo", "edit", "retire")
    assert module_acts(replace(PLAN, repo_id=uuid4())) == ("edit", "confirm", "ignore")
