"""The tool `run` of a reviewer session, with real git and real shell commands. The fake `srt` of
the gate's tests runs the command; one test uses the real one."""

import asyncio
import shlex
import sys
from collections.abc import Sequence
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
from meridian.application.development import sandbox
from meridian.application.development.coding import hide_of
from meridian.application.development.ports import DevRunRow
from meridian.application.development.runs import TIME_USED, Runs
from meridian.application.development.sandbox import GateUnavailable
from meridian.application.development.workspace import Workspaces

# ruff: noqa: F811 (a fixture as a parameter)


@pytest.fixture
async def run(ws: Workspaces, origin: Path, bin_dir: Path) -> DevRunRow:
    commit(origin, {".gitignore": "build/\n"})
    return await start(ws, origin)


async def session(ws: Workspaces, run: DevRunRow, chars: int | None = None) -> Runs:
    return Runs(
        ws, run, await ws.head(run), allowed_domains=("pypi.org",),
        hide=hide_of(ws.folder(run.id)), budget=ReadBudget(chars),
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


@pytest.mark.parametrize(
    ("files", "text"),
    [
        ([("../x", "x")], "../x is not a path inside the repository"),
        ([("a.txt", "x")], "a.txt exists: give the path of a new file"),
        ([("build/a", "x"), ("build/a/b", "x")], "Not a directory: './repo/build/a/b'"),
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


async def test_the_time_of_the_session(
    ws: Workspaces, run: DevRunRow, monkeypatch: pytest.MonkeyPatch
) -> None:
    ran = ws.folder(run.id).root / "ran"
    monkeypatch.setattr(runs_module, "SESSION_SECONDS", 2.0)
    runs = await session(ws, run)
    out = await runs.run(command="sleep 30", files=[])  # only the time that is left
    assert out in ("run 1: stopped after 1 s", "run 1: stopped after 2 s")
    assert await runs.run(command=f"echo x > {ran}", files=[]) == TIME_USED
    assert not ran.exists()

    waiting = await session(ws, run)
    loop = asyncio.get_running_loop()
    async with ws.scratch(run, await ws.head(run), [], wait=loop.time() + 30):  # another session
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
    kill = sandbox._kill

    async def slow(process: asyncio.subprocess.Process) -> None:
        await asyncio.sleep(0.2)  # a second cancel of the work would end this wait
        await kill(process)

    monkeypatch.setattr(sandbox, "_kill", slow)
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
    proof = {"run": 1, "line": "  refund   10000 ", "expected": "at most\n5000"}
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
