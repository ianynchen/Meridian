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
from meridian.application.systems.scan import (
    ScanFailed,
    ScanOutcome,
    scan_repo,
    sextant_version,
)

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


def documents(outcome: ScanOutcome) -> list[tuple[str, str]]:
    return [(m.name, m.markdown) for m in outcome.modules]


async def test_scan_saves_documents_after_enrich_and_deletes_the_folder(
    tmp_path: Path, log: Log
) -> None:
    url, commit = make_bare_repo(tmp_path)
    outcome = await scan_repo(url, "main", SEXTANT, tmp_path / "scratch", 60)
    assert outcome.commit == commit
    # the skipped `docs` module gives no module and no document
    assert [(m.name, m.markdown) for m in outcome.modules] == [
        ("remote", "# remote\n\nAI: described\n"),  # the root is named by the URL's last part
        ("lib", "# lib\n\nAI: described\n"),
    ]
    assert outcome.enrich == {}  # Sextant prints no accepted count
    assert outcome.install_error is None
    assert steps(log()) == ["analyze", "render", "enrich", "render", "enrich"]
    assert scratch_left(tmp_path) == []


async def test_a_repo_of_one_module_gives_the_root_module_with_its_endpoints(
    tmp_path: Path, log: Log, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_SEXTANT_MODE", "one-module")
    url, _ = make_bare_repo(tmp_path)
    outcome = await scan_repo(url, "main", SEXTANT, tmp_path / "scratch", 60)
    assert [(m.key, m.name, m.path, m.inbound) for m in outcome.modules] == [
        (".", "remote", "", {"rest": 3}),  # the repo is one module
    ]


async def test_a_monorepo_gives_each_module_with_its_key_path_and_endpoints(
    tmp_path: Path, log: Log, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_SEXTANT_MODE", "monorepo")
    url, _ = make_bare_repo(tmp_path)
    outcome = await scan_repo(url, "main", SEXTANT, tmp_path / "scratch", 60)
    assert [(m.key, m.name, m.path, m.inbound) for m in outcome.modules] == [
        ("apps/api", "apps/api", "apps/api", {"rest": 3}),
        ("libs/core", "libs/core", "libs/core", {}),
    ]


async def test_a_results_folder_with_no_metadata_file_gives_no_inbound_endpoint(
    tmp_path: Path, log: Log, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_SEXTANT_MODE", "no-metadata")
    url, _ = make_bare_repo(tmp_path)
    outcome = await scan_repo(url, "main", SEXTANT, tmp_path / "scratch", 60)
    assert outcome.modules[0].inbound == {}


async def test_only_whole_counts_of_zero_or_more_are_kept_from_the_metadata_file(
    tmp_path: Path, log: Log, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_SEXTANT_MODE", "bad-metadata")
    url, _ = make_bare_repo(tmp_path)
    outcome = await scan_repo(url, "main", SEXTANT, tmp_path / "scratch", 60)
    assert outcome.modules[0].inbound == {"rest": 2}


async def test_the_root_module_takes_the_repo_name_that_is_given(
    tmp_path: Path, log: Log, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_SEXTANT_MODE", "one-module")
    url, _ = make_bare_repo(tmp_path)  # the URL ends in remote.git
    outcome = await scan_repo(url, "main", SEXTANT, tmp_path / "scratch", 60, repo_name="orders")
    assert [(m.key, m.name) for m in outcome.modules] == [(".", "orders")]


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
    assert documents(outcome) == [("remote", "# remote\n"), ("lib", "# lib\n")]
    assert steps(log()) == ["analyze", "render", "render"]


async def test_enrich_failure_keeps_the_render_document(
    tmp_path: Path, log: Log, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_SEXTANT_MODE", "enrich-fails")
    url, _ = make_bare_repo(tmp_path)
    outcome = await scan_repo(url, "main", SEXTANT, tmp_path / "scratch", 60)
    assert documents(outcome) == [("remote", "# remote\n"), ("lib", "# lib\n")]
    assert outcome.enrich == {"error": "the agent gave no answer"}


async def test_partial_enrich_keeps_the_document_and_its_reason(
    tmp_path: Path, log: Log, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The real Sextant exits 0 on a partial answer and says so on stdout.
    monkeypatch.setenv("FAKE_SEXTANT_MODE", "partial")
    url, _ = make_bare_repo(tmp_path)
    outcome = await scan_repo(url, "main", SEXTANT, tmp_path / "scratch", 60)
    assert documents(outcome)[0] == ("remote", "# remote\n\nAI: described\n")
    assert outcome.enrich == {"error": "max turns reached", "refused": 2}


async def test_no_module_is_a_success_with_no_documents(
    tmp_path: Path, log: Log, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The real Sextant exits 1 with a NoAdapterError traceback for a repo with no build file.
    monkeypatch.setenv("FAKE_SEXTANT_MODE", "no-module")
    url, commit = make_bare_repo(tmp_path)
    outcome = await scan_repo(url, "main", SEXTANT, tmp_path / "scratch", 60)
    assert (outcome.commit, outcome.modules) == (commit, [])
    assert outcome.enrich is None
    assert steps(log()) == ["analyze"]


async def test_analyze_failure_raises_with_its_line(
    tmp_path: Path, log: Log, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_SEXTANT_MODE", "analyze-fails")
    url, _ = make_bare_repo(tmp_path)
    with pytest.raises(ScanFailed) as failed:
        await scan_repo(url, "main", SEXTANT, tmp_path / "scratch", 60)
    assert str(failed.value) == "lib (com.x:lib) failed to analyze: mvn is not on the PATH"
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
    # uv's `error:` line, its prefix removed (it names no package)
    assert outcome.install_error == "No solution found when resolving dependencies"
    assert len(outcome.modules) == 2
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


async def test_a_failed_line_holds_no_local_path_and_no_class_name(
    tmp_path: Path, log: Log, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_SEXTANT_MODE", "path-error")
    url, commit = make_bare_repo(tmp_path)
    with pytest.raises(ScanFailed) as failed:
        await scan_repo(url, "main", SEXTANT, tmp_path / "scratch", 60)
    assert str(failed.value) == "cannot read ./remote/pom.xml (in ./remote)"
    assert failed.value.commit == commit  # the clone worked: the failed scan records it


async def test_an_unexpected_error_is_a_clean_scan_failure(
    tmp_path: Path, log: Log, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FAKE_SEXTANT_MODE", "no-render")
    url, commit = make_bare_repo(tmp_path)
    with pytest.raises(ScanFailed) as failed:
        await scan_repo(url, "main", SEXTANT, tmp_path / "scratch", 60)
    assert str(failed.value) == (
        "[Errno 2] No such file or directory: './remote/.sextant/render/architecture.md'"
    )
    assert failed.value.commit == commit
    assert scratch_left(tmp_path) == []


async def test_a_failed_clone_gives_gits_line_and_no_commit(tmp_path: Path, log: Log) -> None:
    url, _ = make_bare_repo(tmp_path)
    with pytest.raises(ScanFailed) as failed:
        await scan_repo(url, "nope", SEXTANT, tmp_path / "scratch", 60)
    assert str(failed.value) == "Remote branch nope not found in upstream origin"
    assert failed.value.commit is None


# A build tool stand-in: it writes `target/classes/args` (its name and arguments).
TOOL = '#!/bin/sh\nmkdir -p target/classes && echo "$(basename "$0") $*" > target/classes/args\n'


@pytest.mark.parametrize(
    ("files", "built"),
    [
        ({"pom.xml": "<project/>", "mvnw": TOOL}, "mvnw -B -q -DskipTests compile"),
        ({"pom.xml": "<project/>"}, "mvn -B -q -DskipTests compile"),
        ({"build.gradle": "", "gradlew": TOOL}, "gradlew classes -q -x test"),
        ({"settings.gradle.kts": ""}, "gradle classes -q -x test"),
    ],
)
async def test_a_jvm_repo_is_compiled_before_analyze(
    tmp_path: Path,
    log: Log,
    monkeypatch: pytest.MonkeyPatch,
    files: dict[str, str],
    built: str,
) -> None:
    tools = tmp_path / "bin"  # `mvn` and `gradle` on the PATH, for a repo with no wrapper
    tools.mkdir()
    for name in ("mvn", "gradle"):
        (tools / name).write_text(TOOL)
        (tools / name).chmod(0o755)
    monkeypatch.setenv("PATH", f"{tools}{os.pathsep}{os.environ['PATH']}")
    url, _ = make_bare_repo(tmp_path, files)
    await scan_repo(url, "main", SEXTANT, tmp_path / "scratch", 60)
    assert steps(log())[0] == "analyze"
    assert log()[0]["built"] == built


async def test_a_build_failure_fails_the_scan(tmp_path: Path) -> None:
    mvnw = (
        '#!/bin/sh\necho "[INFO] compiling"\necho "error: no symbol in $PWD/A.java" >&2\nexit 1\n'
    )
    url, commit = make_bare_repo(tmp_path, {"pom.xml": "<project/>", "mvnw": mvnw})
    with pytest.raises(ScanFailed) as failed:
        await scan_repo(url, "main", SEXTANT, tmp_path / "scratch", 60)
    assert str(failed.value) == "Build failed: no symbol in ./remote/A.java"
    assert failed.value.commit == commit


# Typical real failures (R19): Maven -q writes all to stdout; Gradle writes javac and its
# "What went wrong" block to stderr.
MAVEN_FAILS = """#!/bin/sh
echo "[ERROR] COMPILATION ERROR : "
echo "[ERROR] $PWD/src/main/java/Order.java:[3,8] cannot find symbol"
echo "  symbol:   class Money"
echo "[ERROR] Failed to execute goal org.apache.maven.plugins:maven-compiler-plugin:3.11.0:compile"
echo "[ERROR] -> [Help 1]"
echo "[ERROR] "
echo "[ERROR] To see the full stack trace of the errors, re-run Maven with the -e switch."
exit 1
"""
MAVEN_NO_COMPILE_ERROR = """#!/bin/sh
echo "[ERROR] [Help 1] http://cwiki.apache.org/confluence/display/MAVEN/MojoExecutionException"
echo "[ERROR] Failed to execute goal on project shop: Could not resolve dependencies"
echo "[ERROR] -> [Help 1]"
exit 1
"""
GRADLE_FAILS = """#!/bin/sh
echo "> Task :compileJava FAILED"
cat >&2 <<END
$PWD/src/main/java/Order.java:3: error: cannot find symbol
  symbol:   class Money

FAILURE: Build failed with an exception.

* What went wrong:
Execution failed for task ':compileJava'.
> Compilation failed; see the compiler error output for details.
END
echo "BUILD FAILED in 2s"
exit 1
"""
GRADLE_NO_COMPILE_ERROR = """#!/bin/sh
cat >&2 <<END
FAILURE: Build failed with an exception.

* What went wrong:
Could not resolve all files for configuration ':compileClasspath'.
END
echo "BUILD FAILED in 2s"
exit 1
"""


@pytest.mark.parametrize(
    ("files", "why"),
    [
        (
            {"pom.xml": "<project/>", "mvnw": MAVEN_FAILS},
            "./remote/src/main/java/Order.java:[3,8] cannot find symbol",
        ),
        (
            {"pom.xml": "<project/>", "mvnw": MAVEN_NO_COMPILE_ERROR},
            "Failed to execute goal on project shop: Could not resolve dependencies",
        ),
        (
            {"build.gradle": "", "gradlew": GRADLE_FAILS},
            "./remote/src/main/java/Order.java:3: error: cannot find symbol",
        ),
        (
            {"build.gradle": "", "gradlew": GRADLE_NO_COMPILE_ERROR},
            "Could not resolve all files for configuration ':compileClasspath'.",
        ),
    ],
)
async def test_a_build_failure_names_the_compiler_error(
    tmp_path: Path, files: dict[str, str], why: str
) -> None:
    url, _ = make_bare_repo(tmp_path, files)
    with pytest.raises(ScanFailed) as failed:
        await scan_repo(url, "main", SEXTANT, tmp_path / "scratch", 60)
    assert str(failed.value) == f"Build failed: {why}"
