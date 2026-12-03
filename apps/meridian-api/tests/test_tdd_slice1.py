"""High-level TDD slice 1 REST surface: start the TDD, describe the current architecture."""

import subprocess
from pathlib import Path

import httpx
from conftest import FakeEngine
from test_documents import settle
from test_slice2 import detail, turn
from test_slice3 import EMPTY_REVIEW, extracted

from meridian.adapters.api import AppDeps
from meridian.application.assistants.engine import EngineCapabilities


async def ratified_frd(client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps) -> str:
    _, frd_id = await extracted(client, engine, deps)
    for s in (await detail(client, frd_id))["suggestions"]:
        assert (await client.post(f"/suggestions/{s['id']}/accept")).status_code == 200
    frd = await detail(client, frd_id)
    for item in frd["items"]:  # the gap report
        assert (
            await client.post(f"/items/{item['id']}/defer", json={"reason": "later"})
        ).status_code == 204
    for feature_id in ("FEAT-ACME-01", "FEAT-ACME-02"):
        for section, fields in (
            ("functional-requirements", {"statement": "Track it.", "feature": feature_id}),
            ("acceptance-criteria", {"criterion": {"shape": "invariant", "always": "Tracked."}}),
        ):
            if section == "acceptance-criteria":
                n = feature_id[-1]
                fields["requirement"] = f"REQ-ACME-00{n}"
            seq = (await detail(client, frd_id))["revision"]["seq"]
            added = await client.post(
                f"/documents/{frd_id}/sections/{section}/items",
                json={"fields": fields, "base_seq": seq},
            )
            assert added.status_code == 201, added.text
    engine.script = [turn(EMPTY_REVIEW)]
    assert (await client.post(f"/documents/{frd_id}/review")).status_code == 202
    await settle(deps)
    seq = (await detail(client, frd_id))["revision"]["seq"]
    done = await client.post(f"/documents/{frd_id}/ratify", json={"revision_seq": seq})
    assert done.status_code == 200, done.text
    return frd_id


async def test_frd_detail_offers_start_not_extract(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    frd = await detail(client, await ratified_frd(client, engine, deps))
    assert frd["can_extract"] is False
    assert frd["can_start_child"] is True
    assert frd["child_type"] == "tdd"
    assert frd["parent_type"] == "prd"


async def test_start_child_then_detail_links_both_ways(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    frd_id = await ratified_frd(client, engine, deps)
    started = await client.post(f"/documents/{frd_id}/child")
    assert started.status_code == 201, started.text
    tdd_id = started.json()["id"]
    frd = await detail(client, frd_id)
    tdd = await detail(client, tdd_id)
    assert [c["id"] for c in frd["children"]] == [tdd_id]
    assert frd["children"][0]["item"] is None
    assert frd["can_start_child"] is False
    assert tdd["parent_id"] == frd_id
    assert tdd["parent_type"] == "frd"
    assert tdd["child_type"] == "low-level-tdd"
    assert tdd["children"] == []


async def test_second_start_is_400(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    frd_id = await ratified_frd(client, engine, deps)
    assert (await client.post(f"/documents/{frd_id}/child")).status_code == 201
    assert (await client.post(f"/documents/{frd_id}/child")).status_code == 400


def make_repo(root: Path) -> Path:
    root.mkdir()
    run = ["git", "-C", str(root), "-c", "user.email=t@t", "-c", "user.name=t"]
    subprocess.run([*run, "init", "-q", "-b", "main"], check=True)
    (root / "a.py").write_text("x = 1\n")
    subprocess.run([*run, "add", "a.py"], check=True)
    subprocess.run([*run, "commit", "-qm", "first"], check=True)
    origin = root.with_name(root.name + ".git")
    subprocess.run([*run, "init", "-q", "--bare", str(origin)], check=True)
    subprocess.run([*run, "remote", "add", "origin", str(origin)], check=True)
    subprocess.run([*run, "push", "-q", "origin", "main"], check=True)
    return root


async def test_describe_with_unknown_source_is_400(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps, tmp_path: Path
) -> None:
    deps.coordinator.runner._sources = {"svc": make_repo(tmp_path / "svc")}
    frd_id = await ratified_frd(client, engine, deps)
    tdd_id = (await client.post(f"/documents/{frd_id}/child")).json()["id"]
    nope = await client.post(f"/documents/{tdd_id}/describe", json={"sources": ["nope"]})
    assert nope.status_code == 400
    assert "nope" in nope.json()["detail"]
    none = await client.post(f"/documents/{tdd_id}/describe", json={"sources": []})
    assert none.status_code == 400


async def test_tdd_detail_lists_source_names_never_paths(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps, tmp_path: Path
) -> None:
    path = make_repo(tmp_path / "svc")
    deps.coordinator.runner._sources = {"svc": path}
    frd_id = await ratified_frd(client, engine, deps)
    tdd_id = (await client.post(f"/documents/{frd_id}/child")).json()["id"]
    tdd = await detail(client, tdd_id)
    assert tdd["sources"] == ["svc"]
    assert tdd["can_describe"] is True
    assert str(path) not in (await client.get(f"/documents/{tdd_id}")).text
    assert (await detail(client, frd_id))["sources"] == []


async def test_tdd_without_sources_cannot_describe(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    frd_id = await ratified_frd(client, engine, deps)
    tdd_id = (await client.post(f"/documents/{frd_id}/child")).json()["id"]
    tdd = await detail(client, tdd_id)
    assert tdd["describable"] is True
    assert tdd["sources"] == []
    assert tdd["can_describe"] is False
    assert (await detail(client, frd_id))["describable"] is False


async def test_research_starts_a_run_and_the_page_shows_its_claims(
    client: httpx.AsyncClient, engine: FakeEngine, deps: AppDeps
) -> None:
    """The start of a research run (docs/components/research.md §5): a document with a
    Research section offers it; code stores the claims of the run."""
    frd_id = await ratified_frd(client, engine, deps)
    tdd_id = (await client.post(f"/documents/{frd_id}/child")).json()["id"]
    assert (await detail(client, tdd_id))["can_research"] is True
    assert (await detail(client, frd_id))["can_research"] is False  # an FRD has no section

    bad = await client.post(
        f"/documents/{tdd_id}/research", json={"sources": [], "subjects": ["weather"]}
    )
    assert bad.status_code == 400 and "weather" in bad.json()["detail"]
    on_frd = await client.post(f"/documents/{frd_id}/research", json={"sources": []})
    assert on_frd.status_code == 400

    looked = {"claim": "Looked for queue libraries.", "status": "nothing-found", "evidence": [],
              "url": "", "quote": "", "inference": "", "use": ""}  # fmt: skip
    engine.script = [turn({"questions": [], "claims": [looked], "open_questions": []})]
    engine.caps = EngineCapabilities(web_search="observed", fetch_url="observed")
    engine.web_calls = ["search: queue library"]
    started = await client.post(
        f"/documents/{tdd_id}/research", json={"sources": [], "subjects": ["libraries"]}
    )
    assert started.status_code == 202 and started.json()["run"]["verb"] == "research"
    await deps.coordinator.wait_idle()

    tdd = await detail(client, tdd_id)
    assert (tdd["run"]["verb"], tdd["run"]["state"]) == ("research", "succeeded")
    sections = {s["id"]: s for s in tdd["sections"]}
    assert "Looked for queue libraries." in str(sections["research"])
