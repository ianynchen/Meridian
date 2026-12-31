"""The links from the scenarios of earlier runs to their tests (MERIDIAN-294): from the merged
runs of a repo and the ratified documents. It starts no agent and no command."""

import hashlib
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from meridian.application.development.ports import (
    DevelopmentDocuments,
    DevelopmentStore,
    DevRunRow,
)
from meridian.application.development.report import in_clone
from meridian.application.docmodel.integration import system_scenarios_id
from meridian.application.docmodel.work_orders import with_ids
from meridian.domain.authoring.model import ITEM_META
from meridian.domain.docmodel import Declaration

_SHOWN = 3  # the scenarios that a problem names


@dataclass(frozen=True)
class Link:
    document_id: UUID  # holds the scenario: the low-level TDD, or the integration plan
    title: str  # of that document
    scenario: str
    item: Mapping[str, object]  # the scenario in the latest ratified revision
    path: str
    name: str
    command: str  # "" when the report had none
    later: bool = False  # its run was merged after the start of the run that reads the links

    @property
    def text(self) -> str:
        """The fields of `item` as lines, for prompts and the sha."""
        return "\n".join(
            f"{k}: {', '.join(map(str, v)) if isinstance(v, list | tuple) else v}"
            for k, v in self.item.items()
            if k not in ITEM_META and v not in (None, "", [], ())
        )

    @property
    def text_sha(self) -> str:
        return hashlib.sha256(self.text.encode()).hexdigest()[:12]


async def links_of(
    store: DevelopmentStore,
    documents: DevelopmentDocuments,
    declaration: Declaration,
    run: DevRunRow,
    own: Sequence[str],
    *,
    before: datetime | None,
) -> list[Link]:
    """One link for each scenario of a document that a merged run of the repo names; the newest
    run gives the place. `own`: the `proof` of `run`, left out for its own document. `before`:
    only runs that were merged before it."""
    holders: dict[UUID, UUID | None] = {}

    async def holder(plan_id: UUID) -> UUID | None:
        """The document that holds the scenarios of a run of this plan; None: the plan is gone."""
        if plan_id not in holders:
            try:
                plan = await documents.document(plan_id)
            except LookupError:
                holders[plan_id] = None
            else:
                integration = system_scenarios_id(declaration.document_type(plan.doc_type))
                holders[plan_id] = plan_id if integration else plan.parent_id
        return holders[plan_id]

    places: dict[tuple[UUID, str], tuple[Mapping[str, object], bool]] = {}
    for merged in await store.merged_tests(run.repo_id):
        if before is not None and merged.merged_at >= before:
            continue
        later = run.started_at is not None and merged.merged_at >= run.started_at
        if merged.tests and (held := await holder(merged.plan_id)) is not None:
            places.update(
                {
                    (held, str(t.get("scenario"))): (_in_repo(t, merged.run_id), later)
                    for t in merged.tests
                }
            )
        for found in merged.places:  # after `tests`: the check of the run saw the newer place
            result = found.get("result")
            key = UUID(str(found["document_id"])), str(found["scenario"])
            if result == "no_test":
                places.pop(key, None)
            elif result == "other_rule" or found.get("judged", result) == "proves":  # its new place
                places[key] = _in_repo(found, merged.run_id), later

    mine = await holder(run.plan_id)
    read: dict[UUID, tuple[str, dict[str, Mapping[str, object]]]] = {}
    links = []
    for (document_id, scenario), (place, later) in places.items():
        if document_id == mine and scenario in own:
            continue
        if document_id not in read:
            read[document_id] = await _ratified(documents, document_id)
        title, items = read[document_id]
        if scenario not in items:
            continue
        path, name, command = (str(place.get(k) or "") for k in ("path", "name", "command"))
        item = items[scenario]
        links.append(Link(document_id, title, scenario, item, path, name, command, later))
    return links


def _in_repo(place: Mapping[str, object], run_id: UUID) -> Mapping[str, object]:
    """`place` with its `path` relative to the root of the repo. An agent can give a path of the
    clone of its run, under any form of the work folder (a symlink): see `Workspaces.folder`."""
    path = str(place.get("path") or "").split(f"/runs/{run_id}/repo/", 1)[-1]
    return {**place, "path": in_clone(path, ()) or path}


async def _ratified(
    documents: DevelopmentDocuments, document_id: UUID
) -> tuple[str, dict[str, Mapping[str, object]]]:
    """The title and the items by id of the latest ratified revision; no item when the document
    is gone or has no ratification."""
    try:
        title = (await documents.document(document_id)).title
        ratified = await documents.latest_ratification(document_id)
    except LookupError:
        return "", {}
    if ratified is None:
        return title, {}
    content = await documents.stored_revision(ratified.revision_id)
    return title, {
        i: item for items in content.structured.values() for i, item in with_ids(items).items()
    }


def touched(links: Sequence[Link], changed: Collection[str]) -> list[Link]:
    """The links whose test file is in `changed`, in the order of `links`."""
    return [link for link in links if link.path in changed]


def changed_problems(
    report: Mapping[str, object], touched: Sequence[Link], clone: Sequence[str] = ()
) -> list[str]:
    """One line for each file of `touched` with no entry in `changed_tests`. `clone`: the forms
    of the clone's root."""
    listed = report.get("changed_tests")
    given = {
        in_clone(str(e.get("path", "")), clone)
        for e in (listed if isinstance(listed, list) else ())
        if isinstance(e, Mapping) and str(e.get("why", "")).strip()
    }
    scenarios: dict[str, dict[str, None]] = {}
    for link in touched:
        if link.path not in given:
            scenarios.setdefault(link.path, {})[link.scenario] = None
    problems = []
    for path, of_file in scenarios.items():
        shown = ", ".join(list(of_file)[:_SHOWN])
        more = len(of_file) - _SHOWN
        problems.append(
            f"You changed {path}, which has the test of {shown}"
            f"{f' and {more} more' if more > 0 else ''}. Add an entry to `changed_tests` for each"
            " test that you changed, moved or removed there, with the reason. When you only added"
            " tests, say so."
        )
    return problems
