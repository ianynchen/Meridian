"""The tool `run` of a reviewer session, with real git and real shell commands. The fake `srt` of
the gate's tests runs the command; one test uses the real one."""

import asyncio
import contextlib
import json
import os
import shlex
import signal
import sys
import time
from collections.abc import Iterator, Sequence
from pathlib import Path

import anyio
import pytest
from test_development_gate import (  # noqa: F401 (fixtures)
    bin_dir,
    commit,
    gone,
    origin,
    owner_config,
    real,
    sh,
    start,
    ws,
)

from meridian.application.assistants.budget import BUDGET_USED, ReadBudget
from meridian.application.development import runs as runs_module
from meridian.application.development import sandbox, workspace
from meridian.application.development.ports import DevRunRow
from meridian.application.development.runs import TIME_USED, Runs
from meridian.application.development.sandbox import GateUnavailable
from meridian.application.development.workspace import Workspaces, hide_of

# ruff: noqa: F811 (a fixture as a parameter)


@pytest.fixture
async def run(ws: Workspaces, origin: Path, bin_dir: Path) -> DevRunRow:
    commit(origin, {".gitignore": "build/\n"})
    return await start(ws, origin)


async def session(
    ws: Workspaces, run: DevRunRow, chars: int | None = None, *, swift_temp: bool = True
) -> Runs:
    return Runs(
        ws, run, await ws.head(run), allowed_domains=("pypi.org",),
        hide=hide_of(ws.folder(run.id)), budget=ReadBudget(chars), swift_temp=swift_temp,
    )  # fmt: skip


def at_head(ws: Workspaces, run: DevRunRow, head: str) -> bool:
    """The clone is at `head`, with no other file, also no ignored one, and no marker."""
    folder = ws.folder(run.id)
    return (
        sh(folder.repo, "rev-parse", "HEAD") == head
        and sh(folder.repo, "status", "--porcelain", "--ignored") == ""
        and not (folder.root / ".meridian-old-code").exists()
    )


async def started(path: Path) -> int:
    """The process id that a command writes in `path`."""
    async with asyncio.timeout(30):
        while not path.exists() or not path.read_text().strip():
            await asyncio.sleep(0.02)
    return int(path.read_text())


def sleeper(ws: Workspaces, run: DevRunRow) -> tuple[str, Path]:
    """A command that changes the clone and then waits for its child, and the child's pid file."""
    pid = ws.folder(run.id).root / "pid"
    return f"echo x >> a.txt; echo x > new; sleep 60 & echo $! > {pid}; wait", pid


@pytest.fixture
def detached(ws: Workspaces, run: DevRunRow) -> Iterator[tuple[str, Path]]:
    """A command that waits, with a child in its own session that holds the output: no kill of the
    group reaches that child, so the test stops it."""
    pid = ws.folder(run.id).root / "pid"
    code = (
        "import subprocess; p = subprocess.Popen(['sleep', '30'], start_new_session=True);"
        f" print(p.pid, file=open('{pid}', 'w'))"
    )
    yield f'"{sys.executable}" -c "{code}"; sleep 30', pid
    with contextlib.suppress(ProcessLookupError):
        os.kill(int(pid.read_text()), signal.SIGKILL)


def gone_before_the_put_back(
    ws: Workspaces, pid: Path, monkeypatch: pytest.MonkeyPatch
) -> list[bool]:
    """For each put-back of the clone: the child had ended when it began."""
    seen: list[bool] = []
    back = ws._back

    async def checked(repo: Path, marker: Path, head: str, own: Sequence[Path] = ()) -> None:
        seen.append(gone(int(pid.read_text())))
        await asyncio.sleep(0.1)  # time for more cancels
        await back(repo, marker, head, own)

    monkeypatch.setattr(ws, "_back", checked)
    return seen


async def test_the_tool_names_its_two_fields(ws: Workspaces, run: DevRunRow) -> None:
    tool = (await session(ws, run)).tool
    assert tool.name == "run"
    assert tool.description == (
        "Run a shell command from the root of the repository at the head, after the new `files`"
        " are written. The files and each change are removed after the command. It gives"
        " `run <n>: exit <code>` and the last 200 lines of the output."
    )
    assert tool.input_schema["required"] == ["command", "files"]
    assert await tool.handler(command="echo ok", files=[]) == "run 1: exit 0\nok"


async def test_a_run_gives_its_number_its_exit_code_and_its_output(
    ws: Workspaces, run: DevRunRow
) -> None:
    runs, head = await session(ws, run), await ws.head(run)
    files = [{"path": "tests/new.txt", "text": "one\ntwo\n"}]
    out = await runs.run(command="cat tests/new.txt; exit 3", files=files)
    assert out == "run 1: exit 3\none\ntwo"
    assert at_head(ws, run, head)
    again = 'cat tests/new.txt; echo "[$PYTHONDONTWRITEBYTECODE]"'
    out = await runs.run(command=again, files=[])
    assert out.startswith("run 2: exit 0\ncat: ") and out.endswith("\n[1]")


async def test_the_output_is_cut_and_clean(ws: Workspaces, run: DevRunRow) -> None:
    runs = await session(ws, run)
    out = await runs.run(
        command="i=0; while [ $i -lt 300 ]; do echo l$i; i=$((i+1)); done", files=[]
    )
    assert out.split("\n") == ["run 1: exit 0", *(f"l{i}" for i in range(100, 300))]
    out = await runs.run(command=r"pwd; printf 'a\000b\n'", files=[])
    assert out == "run 2: exit 0\n./repo\nab"
    code = "print('x' * 30000 + 'end')"
    out = await runs.run(command=f'"{sys.executable}" -c "{code}"', files=[])
    assert out == "run 3: exit 0\n" + "x" * 19997 + "end"


async def test_the_output_shows_routes_and_hides_local_paths_and_passwords(
    ws: Workspaces, run: DevRunRow
) -> None:
    home = Path.home()
    shown = {
        "assert '/orders/7' == '/orders/8'": "assert '/orders/7' == '/orders/8'",
        "GET /orders/7 -> 500": "GET /orders/7 -> 500",
        "redirect to /login?next=/admin": "redirect to /login?next=/admin",
        f"GET /orders/7 in {home}/a.py:3": "GET /orders/7 in <path>:3",
        f"report: file://{home}/report.html": "report: file:<path>",
        "/opt/x /etc/hosts /tmp/y": "<path> <path> <path>",
        "HTTPS_PROXY=http://srt:p4ss@localhost:3128": "HTTPS_PROXY=http://<hidden>@localhost:3128",
        "X_PROXY_PASSWORD=p4ss": "X_PROXY_PASSWORD=<hidden>",
        "Proxy-Authorization: Basic YWJj/ZA==": "Proxy-Authorization: Basic <hidden>",
        "curl -x srt:p4ss@localhost:3128 /orders": "curl -x localhost:3128 /orders",
    }
    files = [{"path": "out.txt", "text": "\n".join(shown)}]
    out = await (await session(ws, run)).run(command="cat out.txt", files=files)
    assert out.split("\n") == ["run 1: exit 0", *shown.values()]


@pytest.mark.parametrize(
    ("files", "text"),
    [
        ([("../x", "x")], "../x is not a path inside the repository"),
        ([("a.txt", "x")], "a.txt exists: give the path of a new file"),
        ([("build/a", "x"), ("build/a/b", "x")], "Not a directory: './repo/build/a/b'"),
        ([("ok.py", "x"), ("nul.bin", "a\0b")], "nul.bin holds a NUL character"),
        ([("build/" + "n" * 300, "x")], "File name too long: './repo/build/nnn"),
    ],
)
async def test_a_refused_file_takes_no_number(
    ws: Workspaces, run: DevRunRow, files: list[tuple[str, str]], text: str
) -> None:
    runs, head = await session(ws, run), await ws.head(run)
    with pytest.raises(ValueError) as refused:
        await runs.run(command="echo no", files=[{"path": p, "text": t} for p, t in files])
    assert text in str(refused.value)
    assert at_head(ws, run, head)
    assert await runs.run(command="echo ok", files=[]) == "run 1: exit 0\nok"


async def test_no_srt_is_an_error_of_the_tool(
    ws: Workspaces, run: DevRunRow, monkeypatch: pytest.MonkeyPatch
) -> None:
    runs = await session(ws, run)
    monkeypatch.setattr("shutil.which", lambda _: None)
    with pytest.raises(GateUnavailable, match="needs srt"):
        await runs.run(command="echo no", files=[])


async def test_a_command_past_its_limit_is_stopped(
    ws: Workspaces, run: DevRunRow, monkeypatch: pytest.MonkeyPatch
) -> None:
    runs, head = await session(ws, run), await ws.head(run)
    command, pid = sleeper(ws, run)
    seen = gone_before_the_put_back(ws, pid, monkeypatch)
    monkeypatch.setattr(runs_module, "COMMAND_SECONDS", 1.0)
    assert await runs.run(command=command, files=[]) == "run 1: stopped after 1 s"
    assert seen == [True]
    assert at_head(ws, run, head)
    monkeypatch.setattr(runs_module, "COMMAND_SECONDS", 30.0)
    assert await runs.run(command="echo ok", files=[]) == "run 2: exit 0\nok"


async def test_a_background_child_does_not_hold_the_result(ws: Workspaces, run: DevRunRow) -> None:
    runs = await session(ws, run)
    pid = ws.folder(run.id).root / "pid"
    began = time.monotonic()
    command = f"sleep 30 & echo $! > {pid}; echo result 1; exit 1"
    assert await runs.run(command=command, files=[]) == "run 1: exit 1\nresult 1"
    assert time.monotonic() - began < 15
    assert gone(int(pid.read_text()))


async def test_a_detached_child_does_not_hold_the_limit(
    ws: Workspaces, run: DevRunRow, detached: tuple[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    runs = await session(ws, run)
    monkeypatch.setattr(runs_module, "COMMAND_SECONDS", 3.0)
    began = time.monotonic()
    assert await runs.run(command=detached[0], files=[]) == "run 1: stopped after 3 s"
    assert time.monotonic() - began < 15


async def test_a_detached_child_does_not_hold_close(
    ws: Workspaces, run: DevRunRow, detached: tuple[str, Path]
) -> None:
    runs, head = await session(ws, run), await ws.head(run)
    call = asyncio.create_task(runs.run(command=detached[0], files=[]))
    await started(detached[1])
    began = time.monotonic()
    await runs.close()
    assert time.monotonic() - began < 15
    assert at_head(ws, run, head)
    with pytest.raises(asyncio.CancelledError):
        await call


async def test_a_failed_put_back_does_not_say_that_the_command_did_not_run(
    ws: Workspaces, run: DevRunRow, monkeypatch: pytest.MonkeyPatch
) -> None:
    runs = await session(ws, run)

    async def failed(*_: object) -> None:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(ws, "_back", failed)
    with pytest.raises(ValueError) as error:
        await runs.run(command="echo ok", files=[])
    assert str(error.value) == "the run has no result: [Errno 13] Permission denied"


async def test_the_time_of_the_session(
    ws: Workspaces, run: DevRunRow, monkeypatch: pytest.MonkeyPatch
) -> None:
    ran = ws.folder(run.id).root / "ran"
    clock = asyncio.get_running_loop().time
    monkeypatch.setattr(runs_module, "SESSION_SECONDS", 300.0)  # less than one command can have
    before = clock()
    runs = await session(ws, run)
    after = clock()
    deadlines: list[float] = []

    async def stopped(_: str, *, deadline: float, **__: object) -> tuple[int, str]:
        deadlines.append(deadline)
        raise TimeoutError

    with monkeypatch.context() as patch:
        patch.setattr(runs_module, "shell", stopped)
        assert (await runs.run(command="x", files=[])).startswith("run 1: stopped after ")
    # only the time that is left (a float sum, so not exact)
    assert before + 300 - 0.001 <= deadlines[0] <= after + 300 + 0.001

    monkeypatch.setattr(runs, "_end", clock())
    assert await runs.run(command=f"echo x > {ran}", files=[]) == TIME_USED
    monkeypatch.setattr(runs_module, "SESSION_SECONDS", 0.5)
    async with ws.scratch(run, await ws.head(run), [], wait=clock() + 30):  # another session
        waiting = await session(ws, run)
        assert await waiting.run(command=f"echo x > {ran}", files=[]) == TIME_USED
    assert not ran.exists()


async def test_a_used_read_budget_runs_nothing(ws: Workspaces, run: DevRunRow) -> None:
    ran = ws.folder(run.id).root / "ran"
    runs = await session(ws, run, chars=30)
    assert await runs.run(command="echo ok", files=[]) == "run 1: exit 0\nok"
    assert await runs.run(command="echo 12345678901234567890", files=[]) == BUDGET_USED
    assert await runs.run(command=f"echo x > {ran}", files=[]) == BUDGET_USED
    assert not ran.exists()


async def test_a_call_that_waits_runs_nothing_when_the_budget_is_used(
    ws: Workspaces, run: DevRunRow
) -> None:
    ran = ws.folder(run.id).root / "ran"
    runs = await session(ws, run, chars=10)
    both = (runs.run(command=c, files=[]) for c in ("echo long", f"echo x > {ran}"))
    assert await asyncio.gather(*both) == [BUDGET_USED, BUDGET_USED]
    assert not ran.exists()


async def test_close_stops_the_command_and_gives_the_clean_clone(
    ws: Workspaces, run: DevRunRow, monkeypatch: pytest.MonkeyPatch
) -> None:
    runs, head = await session(ws, run), await ws.head(run)
    command, pid = sleeper(ws, run)
    seen = gone_before_the_put_back(ws, pid, monkeypatch)
    files = [{"path": "build/x.py", "text": "x\n"}]
    call = asyncio.create_task(runs.run(command=command, files=files))
    await started(pid)
    await runs.close()
    assert seen == [True]
    assert at_head(ws, run, head)
    with pytest.raises(asyncio.CancelledError):
        await call
    with pytest.raises(ValueError, match="the session is closed"):
        await runs.run(command="echo no", files=[])


async def test_many_cancels_leave_a_clean_clone(
    ws: Workspaces, run: DevRunRow, monkeypatch: pytest.MonkeyPatch
) -> None:
    runs, head = await session(ws, run), await ws.head(run)
    command, pid = sleeper(ws, run)
    seen = gone_before_the_put_back(ws, pid, monkeypatch)
    files = [{"path": "build/x.py", "text": "x\n"}]
    with anyio.CancelScope() as scope:  # anyio sends its cancel again and again
        async with anyio.create_task_group() as group:

            async def handler() -> None:
                try:
                    await runs.run(command=command, files=files)
                finally:
                    await runs.close()  # in the cancelled scope too

            group.start_soon(handler)
            await started(pid)
            scope.cancel()
    assert scope.cancelled_caught
    assert seen == [True]
    assert at_head(ws, run, head)


async def test_close_waits_for_a_command_that_the_engine_dropped(
    ws: Workspaces, run: DevRunRow, monkeypatch: pytest.MonkeyPatch
) -> None:
    runs, head = await session(ws, run), await ws.head(run)
    command, pid = sleeper(ws, run)
    seen = gone_before_the_put_back(ws, pid, monkeypatch)
    kill = sandbox.kill_group

    async def slow(process: asyncio.subprocess.Process) -> None:
        await asyncio.sleep(0.2)  # a second cancel of the work would end this wait
        await kill(process)

    monkeypatch.setattr(sandbox, "kill_group", slow)
    call = asyncio.create_task(runs.run(command=command, files=[]))
    await started(pid)
    for _ in range(3):
        call.cancel()
        await asyncio.sleep(0)
    with pytest.raises(asyncio.CancelledError):
        await call
    await asyncio.sleep(0.05)  # the work has its first cancel
    closing = asyncio.create_task(runs.close())
    for _ in range(3):
        await asyncio.sleep(0.01)
        closing.cancel()
    with pytest.raises(asyncio.CancelledError):  # the cancel goes up, after the put-back
        await closing
    assert seen == [True]
    assert at_head(ws, run, head)


async def test_check_takes_the_line_of_the_run(
    ws: Workspaces, run: DevRunRow, monkeypatch: pytest.MonkeyPatch
) -> None:
    runs = await session(ws, run)
    assert runs.check(None) == {}
    text = "def refund():\n    return 10000\n\n\nprint('refund  ', refund())\nraise SystemExit(1)\n"
    files = [{"path": "t.py", "text": text}]
    command = f"{shlex.quote(sys.executable)}  t.py"
    assert await runs.run(command=command, files=files) == "run 1: exit 1\nrefund 10000"
    proof = {"run": 1, "line": "  refund   10000 ", "expected": "at \0most\n5000"}
    good = {
        "command": command, "files": files, "line": "refund 10000", "expected": "at most 5000",
        "exit": 1, "output": "run 1: exit 1\nrefund 10000",
    }  # fmt: skip
    assert runs.check(proof) == {"proof": good}
    assert runs.check(proof | {"line": "run 1: exit 1"}) == {
        "proof": good | {"line": "run 1: exit 1"}
    }

    many = "i=1; while [ $i -le 100 ]; do echo l$i; i=$((i+1)); done"
    await runs.run(command=many, files=[])
    for line, first, last in (("l50", "l30", "l69"), ("l100", "l61", "l100")):
        found = runs.check({"run": 2, "line": line, "expected": "x"})["proof"]
        assert isinstance(found, dict)
        shown = found["output"].split("\n")
        assert (len(shown), shown[0], shown[-1]) == (40, first, last)

    monkeypatch.setattr(runs_module, "COMMAND_SECONDS", 1.0)
    await runs.run(command="sleep 30", files=[])
    stopped = "run 3: stopped after 1 s"
    assert runs.check({"run": 3, "line": stopped, "expected": "it ends"}) == {
        "proof": {
            "command": "sleep 30", "files": [], "line": stopped, "expected": "it ends",
            "exit": None, "output": stopped,
        }
    }  # fmt: skip


@pytest.mark.parametrize(
    ("number", "line", "reason"),
    [
        (2, "ok", "there is no run 2 in this session"),
        (0, "ok", "there is no run 0 in this session"),
        (1, " \n", "the line is blank"),
        (1, "o", "run 1 does not have this line"),
    ],
)
async def test_check_refuses_a_proof(
    ws: Workspaces, run: DevRunRow, number: int, line: str, reason: str
) -> None:
    runs = await session(ws, run)
    await runs.run(command="echo ok", files=[])
    raw = {"run": number, "line": line, "expected": "x"}
    assert runs.check(raw) == {"proof_refused": reason}


async def test_the_real_sandbox_lets_no_command_commit(
    ws: Workspaces, run: DevRunRow, bin_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real(bin_dir, "srt")
    runs, head = await session(ws, run), await ws.head(run)
    out = await runs.run(command="git commit --allow-empty -m x", files=[])
    assert out.startswith("run 1: exit ") and not out.startswith("run 1: exit 0")
    assert await ws.head(run) == head
    out = await runs.run(command="echo x > new.txt && cat new.txt", files=[])
    assert out == "run 2: exit 0\nx"
    assert at_head(ws, run, head)
    # the sandbox's own processes end with the command at its limit
    command, pid = sleeper(ws, run)
    seen = gone_before_the_put_back(ws, pid, monkeypatch)
    monkeypatch.setattr(runs_module, "COMMAND_SECONDS", 5.0)
    assert await runs.run(command=command, files=[]) == "run 3: stopped after 5 s"
    assert seen == [True]


@pytest.mark.parametrize("csharp", [False, True])
async def test_only_a_csharp_repo_gives_a_reviewer_the_certificate_service(
    ws: Workspaces, origin: Path, bin_dir: Path, tmp_path: Path, csharp: bool
) -> None:
    commit(origin, {"src/Shop.csproj" if csharp else "pom.xml": "x\n"})
    runs = await session(ws, await start(ws, origin))
    assert await runs.run(command="echo ok", files=[]) == "run 1: exit 0\nok"
    settings = json.loads((tmp_path / "srt.log.settings").read_text())
    assert settings.get("enableWeakerNetworkIsolation", False) is csharp
    assert settings["network"].get("allowLocalBinding", False) is csharp
    # outside every folder that a run can write
    assert Path((tmp_path / "srt.log").read_text().splitlines()[2]).parent.parent == (
        ws._work_dir / "own"
    )


@pytest.mark.parametrize("on", [True, False])
async def test_a_reviewer_of_a_swift_repo_gets_the_temp_folder_with_the_switch_on(
    ws: Workspaces, origin: Path, bin_dir: Path, tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch, on: bool,
) -> None:  # fmt: skip
    monkeypatch.setattr(workspace, "user_temp", lambda: Path("/temp"))
    commit(origin, {"Package.swift": "x\n"})
    run = await start(ws, origin)
    runs = await session(ws, run, swift_temp=on)
    assert await runs.run(command="echo ok", files=[]) == "run 1: exit 0\nok"
    files = json.loads((tmp_path / "srt.log.settings").read_text())["filesystem"]
    folder = ws.folder(run.id)
    assert files["allowWrite"] == [str(folder.root), *(["/temp"] if on else [])]
    assert files["denyWrite"] == [str(folder.repo / ".git")]
