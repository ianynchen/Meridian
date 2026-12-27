"""A repo of each language builds and tests in the sandbox of a run: real `srt`, real registries.

It calls no model. It skips unless `MERIDIAN_RUN_SANDBOX_LIVE=1`; never in CI."""

import asyncio
import os
import shutil
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest

from meridian.application.development.ports import DevRunRow
from meridian.application.development.sandbox import exe, shell
from meridian.application.development.settings import DEFAULT_DOMAINS
from meridian.application.development.workspace import Workspaces

OWN_GATE = True
pytestmark = pytest.mark.skipif(
    os.environ.get("MERIDIAN_RUN_SANDBOX_LIVE") != "1", reason="MERIDIAN_RUN_SANDBOX_LIVE is not 1"
)

GO = {
    "go.mod": "module example.com/refund\ngo 1.24\nrequire github.com/google/uuid v1.6.0\n",
    "refund.go": 'package refund\n\nimport "github.com/google/uuid"\n\n'
    "func ID() string { return uuid.NewString() }\n",
    "refund_test.go": 'package refund\n\nimport "testing"\n\n'
    'func TestID(t *testing.T) {\n\tif ID() == "" {\n\t\tt.Fatal("empty")\n\t}\n}\n',
}
RUST = {
    "Cargo.toml": '[package]\nname = "refund"\nversion = "0.1.0"\nedition = "2021"\n'
    '[dependencies]\nitoa = "1"\n',
    "src/lib.rs": "pub fn text(n: i64) -> String { itoa::Buffer::new().format(n).to_string() }\n"
    '#[test]\nfn five() { assert_eq!(text(5), "5"); }\n',
}


def make_run() -> DevRunRow:
    return DevRunRow(
        id=uuid4(), tdd_id=uuid4(), plan_id=uuid4(), plan_revision_id=uuid4(),
        component="c", work_order="w1", title="t", repo_id=uuid4(), branch="meridian/w1",
        base_ref="main", base_sha=None, head_sha=None, state="gate",
        tier_start="standard", tier_now="standard", session_id=None, report={},
        gap_document_id=None, gap_thread_id=None, stop_reason=None, error=None,
        created_at=datetime.now(UTC), started_at=None, ended_at=None,
        rounds_pre=0, reviewed_sha=None, pr_number=None, pr_url=None,
    )  # fmt: skip


@pytest.mark.parametrize(
    ("tool", "files", "command"),
    [
        ("go", GO, "go mod tidy && go test ./..."),
        ("cargo", RUST, "cargo test -q"),
        ("uvx", {}, "uvx --from iniconfig==2.1.0 python -c 'import iniconfig'"),
    ],
    ids=["go", "rust", "python"],
)
async def test_a_repo_with_a_dependency_builds_and_tests(
    tmp_path: Path, tool: str, files: dict[str, str], command: str
) -> None:
    if not shutil.which(tool):
        pytest.skip(f"no {tool}")
    workspaces = Workspaces(tmp_path / "work")
    run = make_run()
    folder = workspaces.folder(run.id)
    folder.repo.mkdir(parents=True)
    for name, text in files.items():
        (folder.repo / name).parent.mkdir(parents=True, exist_ok=True)
        (folder.repo / name).write_text(text)
    own = tmp_path / "own"
    own.mkdir()
    settings = workspaces.srt_settings(
        run, own, allowed_domains=DEFAULT_DOMAINS, local_binding=False
    )

    code, out = await shell(
        command, srt=exe("srt"), settings=settings, folder=folder, hide=(),
        deadline=asyncio.get_running_loop().time() + 120, lines=40,
    )  # fmt: skip

    assert code == 0, out
    await workspaces.remove(run.id)
    assert not folder.root.exists()  # a read-only cache would stay for ever
