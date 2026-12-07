"""The scan job against a local bare repo, with `fake_sextant.py` as the Sextant command."""

import asyncio
import json
import os
import sys
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest
from systems_repos import make_bare_repo

from meridian.application.systems.model import SextantSettings
from meridian.application.systems.scan import ScanFailed, scan_repo, sextant_version

FAKE = Path(__file__).with_name("fake_sextant.py")
SEXTANT = SextantSettings(
    command=(sys.executable, str(FAKE)), auth="api-key", model="claude-x", api_key="key-1"
)

type Log = Callable[[], list[dict[str, object]]]


@pytest.fixture
def log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Log:
    path = tmp_path / "sextant.log"
    monkeypatch.setenv("FAKE_SEXTANT_LOG", str(path))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "ambient")  # Meridian's own key reaches no child
    return lambda: [json.loads(line) for line in path.read_text().splitlines()]


def steps(entries: list[dict[str, object]]) -> list[str]:
    return [entry["argv"][1] for entry in entries]  # type: ignore[index]


def scratch_left(tmp_path: Path) -> list[Path]:
    return list((tmp_path / "scratch").iterdir())


async def test_scan_saves_documents_after_enrich_and_deletes_the_folder(
    tmp_path: Path, log: Log
) -> None:
    url, commit = make_bare_repo(tmp_path)
    outcome = await scan_repo(url, "main", SEXTANT, tmp_path / "scratch", 60)
    assert outcome.commit == commit
    assert outcome.modules == 2  # the skipped `docs` module gives no document
    assert outcome.documents == [
        ("remote", "# remote\n\nAI: described\n"),  # the root is named by the URL's last part
        ("lib", "# lib\n\nAI: described\n"),
    ]
    assert outcome.enrich == {}  # Sextant prints no accepted count
    assert outcome.install_error is None
    assert steps(log()) == ["analyze", "render", "enrich", "render", "enrich"]
    assert scratch_left(tmp_path) == []


async def test_analyze_gets_allow_resolve(tmp_path: Path, log: Log) -> None:
    url, _ = make_bare_repo(tmp_path)
    await scan_repo(url, "main", SEXTANT, tmp_path / "scratch", 60)
    analyze = log()[0]["argv"]
    assert analyze[:3] == ["module", "analyze", "--allow-resolve"]  # type: ignore[index]


async def test_api_key_reaches_only_the_enrich_process(tmp_path: Path, log: Log) -> None:
    url, _ = make_bare_repo(tmp_path)
    await scan_repo(url, "main", SEXTANT, tmp_path / "scratch", 60)
    for entry in log():
        argv: list[str] = entry["argv"]  # type: ignore[assignment]
        if argv[1] == "enrich":
            assert argv[3:] == ["--workspace", argv[4], "--auth", "api-key", "--model", "claude-x"]
            assert entry["key"] == "key-1"
        else:
            assert entry["key"] is None


async def test_no_auth_skips_enrich(tmp_path: Path, log: Log) -> None:
    url, _ = make_bare_repo(tmp_path)
    sextant = replace(SEXTANT, auth=None, model=None, api_key=None)
    outcome = await scan_repo(url, "main", sextant, tmp_path / "scratch", 60)
    assert outcome.enrich is None
    assert outcome.documents == [("remote", "# remote\n"), ("lib", "# lib\n")]
    assert steps(log()) == ["analyze", "render", "render"]


async def test_enrich_failure_keeps_the_render_document(
    tmp_path: Path, log: Log, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_SEXTANT_MODE", "enrich-fails")
    url, _ = make_bare_repo(tmp_path)
    outcome = await scan_repo(url, "main", SEXTANT, tmp_path / "scratch", 60)
    assert outcome.documents == [("remote", "# remote\n"), ("lib", "# lib\n")]
    assert outcome.enrich == {"error": "Error: the agent gave no answer"}


async def test_partial_enrich_keeps_the_document_and_its_reason(
    tmp_path: Path, log: Log, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The real Sextant exits 0 on a partial answer and says so on stdout.
    monkeypatch.setenv("FAKE_SEXTANT_MODE", "partial")
    url, _ = make_bare_repo(tmp_path)
    outcome = await scan_repo(url, "main", SEXTANT, tmp_path / "scratch", 60)
    assert outcome.documents[0] == ("remote", "# remote\n\nAI: described\n")
    assert outcome.enrich == {"error": "max turns reached", "refused": 2}


async def test_no_module_is_a_success_with_no_documents(
    tmp_path: Path, log: Log, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The real Sextant exits 1 with a NoAdapterError traceback for a repo with no build file.
    monkeypatch.setenv("FAKE_SEXTANT_MODE", "no-module")
    url, commit = make_bare_repo(tmp_path)
    outcome = await scan_repo(url, "main", SEXTANT, tmp_path / "scratch", 60)
    assert (outcome.commit, outcome.modules, outcome.documents) == (commit, 0, [])
    assert outcome.enrich is None
    assert steps(log()) == ["analyze"]


async def test_analyze_failure_raises_with_its_line(
    tmp_path: Path, log: Log, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_SEXTANT_MODE", "analyze-fails")
    url, _ = make_bare_repo(tmp_path)
    with pytest.raises(ScanFailed) as failed:
        await scan_repo(url, "main", SEXTANT, tmp_path / "scratch", 60)
    assert str(failed.value) == "Error: lib (com.x:lib) failed to analyze: mvn is not on the PATH"
    assert scratch_left(tmp_path) == []


async def test_time_cap_kills_and_fails(
    tmp_path: Path, log: Log, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_SEXTANT_MODE", "sleep")
    url, _ = make_bare_repo(tmp_path)
    started = time.monotonic()
    with pytest.raises(ScanFailed) as failed:
        await scan_repo(url, "main", SEXTANT, tmp_path / "scratch", 1)
    assert str(failed.value) == "The scan took longer than 1 min"
    assert time.monotonic() - started < 10
    child: int = log()[0]["child"]  # type: ignore[assignment]
    for _ in range(50):  # the child of the Sextant process dies with its group
        try:
            os.kill(child, 0)
        except ProcessLookupError:
            break
        await asyncio.sleep(0.1)
    else:
        pytest.fail("the Sextant process group was not killed")
    assert scratch_left(tmp_path) == []


async def test_install_failure_is_kept_and_the_scan_goes_on(
    tmp_path: Path, log: Log, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("UV_OFFLINE", "1")
    url, _ = make_bare_repo(tmp_path, {"requirements.txt": "does-not-exist-xyz-139\n"})
    outcome = await scan_repo(url, "main", SEXTANT, tmp_path / "scratch", 120)
    assert outcome.install_error is not None
    assert outcome.install_error.lower().startswith("error:")  # uv's line names no package
    assert len(outcome.documents) == 2
    assert steps(log())[0] == "analyze"


async def test_uv_lock_repo_is_installed_with_uv_sync_frozen(tmp_path: Path, log: Log) -> None:
    # The lock predates the dependency in pyproject.toml, and that package does not exist:
    # only `uv sync --frozen` installs from the lock as it is; `uv sync` or `uv pip install`
    # would resolve the dependency and fail.
    pyproject = (
        '[project]\nname = "tiny"\nversion = "0.1.0"\nrequires-python = ">=3.11"\n'
        'dependencies = ["does-not-exist-xyz-139"]\n\n[tool.uv]\npackage = false\n'
    )
    lock = (
        'version = 1\nrevision = 3\nrequires-python = ">=3.11"\n\n'
        '[[package]]\nname = "tiny"\nversion = "0.1.0"\nsource = { virtual = "." }\n'
    )
    url, _ = make_bare_repo(tmp_path, {"pyproject.toml": pyproject, "uv.lock": lock})
    outcome = await scan_repo(url, "main", SEXTANT, tmp_path / "scratch", 120)
    assert outcome.install_error is None
    assert log()[0]["venv"] is True  # `.venv` at the root, where Sextant looks


async def test_sextant_version_reads_the_flag() -> None:
    assert await sextant_version(SEXTANT) == "9.9.9"
