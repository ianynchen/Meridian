"""Planted bugs for JavaScript and TypeScript with StrykerJS (MERIDIAN-240), an `Adapter` of
`plantedbugs.py`: starts the tool. `mutationreport.py` reads its report, `jspackages.py` has the
package of a file and its test runner."""

import asyncio
import json
import logging
import math
import re
import shlex
from collections.abc import Iterable, Mapping, Sequence
from functools import partial
from pathlib import PurePosixPath

from meridian.application.development.jspackages import package_of, runner_of
from meridian.application.development.languages import is_config
from meridian.application.development.mutationreport import read_report
from meridian.application.development.plantedbugs import (
    Bench,
    NotDone,
    Target,
    Tried,
    run_each,
)
from meridian.application.development.plantedfindings import blocks

logger = logging.getLogger(__name__)

_VERSION = "10.2.0"
_CODE = re.compile(r"(?<!\.d)\.(?:[jt]sx?|[mc][jt]s)$")
#: Files that set up tools: no test asserts on one.
_SET_UP = re.compile(r"\.(?:config|setup|stories)\.[^./]+$")
_LOG = re.compile(r"\b(?:console|logger|log)\.\w+\(")
#: In brackets, a character is no pattern. `{` and `}` are plain characters without a comma.
_PATTERN = re.compile(r"[\[\]()*?]")
#: StrykerJS ends with it after each problem of the first run but a red test.
_UNCLEAR = "Something went wrong in the initial test run"


class StrykerJs:
    language = "javascript"

    def takes(self, path: str) -> bool:
        return bool(_CODE.search(path)) and not _SET_UP.search(path) and not is_config(path)

    async def run(self, bench: Bench, targets: Sequence[Target]) -> Tried:
        return await run_each(
            "StrykerJS", "package", targets, partial(package_of, bench.repo), partial(_run, bench)
        )


async def _run(
    bench: Bench, n: int, package: PurePosixPath, files: Mapping[str, Iterable[int]]
) -> Tried:
    runner, version = runner_of(bench.repo, package)
    mutate = [
        f"{_PATTERN.sub(r'[\g<0>]', str(PurePosixPath(path).relative_to(package)))}:{a}-{b}"
        for path, lines in files.items()
        for a, b in blocks(lines)
    ]
    name = str(n)
    code, output = await _start(bench, name, package, runner, version, mutate, "perTest")
    if code and runner == "jest" and _UNCLEAR in output:
        # its runner also fails when the tests pass, but one has an environment of its own
        # (`@jest-environment`) and so gives no coverage
        name = f"{n}-off"
        code, _ = await _start(bench, name, package, runner, version, mutate, "off")
    report = f"report-{name}.json"
    if code or not (bench.out / report).exists():
        logger.warning("planted bugs (javascript): StrykerJS gave no report, exit %d", code)
        raise _why(output)
    # the paths of the report start at the package
    mutants = read_report(bench.read(report), "StrykerJS", lambda name: str(package / name))
    return Tried(tuple(m.bug for m in mutants if not _LOG.search(m.text)))


async def _start(
    bench: Bench, name: str, package: PurePosixPath, runner: str, version: str,
    mutate: Sequence[str], coverage: str,
) -> tuple[int, str]:  # fmt: skip
    """The exit code and the output of one run, whose report is `report-<name>.json`."""
    plugin = f"@stryker-mutator/{runner}-runner"
    config = f"config-{name}.json"
    left = bench.deadline - asyncio.get_running_loop().time()
    options = {
        "testRunner": runner,
        "plugins": [plugin],
        "reporters": ["json"],
        "jsonReporter": {"fileName": str(bench.out / f"report-{name}.json")},
        # in the clone, which is lent and put back: a copy in another folder does not find the
        # `node_modules` and the config files above the package
        "inPlace": True,
        "tempDirName": str(bench.out / f"temp-{name}"),
        # only TypeScript can fail on types; the default also writes into built `.js` files
        "disableTypeChecks": "**/*.{ts,tsx,mts,cts}",
        "coverageAnalysis": coverage,
        "concurrency": 4,
        # the limit of the step comes first: the tool's own one looks like red tests
        "dryRunTimeoutMinutes": math.ceil(left / 60),
        "allowConsoleColors": False,
        "mutator": {"excludedMutations": ["StringLiteral"]},
        "mutate": mutate,
    }
    bench.write(config, json.dumps(options))
    tools = (f"@stryker-mutator/core@{_VERSION}", f"{plugin}@{_VERSION}", f"{runner}@{version}")
    return await bench.shell(
        f"cd {shlex.quote(str(bench.repo / package))} && npx --yes"
        f" {' '.join(f'--package={t}' for t in tools)}"
        f" stryker run {shlex.quote(str(bench.out / config))}",
        bench.deadline,
        local_ports=True,  # its processes talk to each other over one
    )


def _why(output: str) -> NotDone:
    if "in the initial test run" in output:
        return NotDone("baseline", "the tests fail before a bug is planted")
    if "No tests were executed" in output:
        return NotDone("no_tests", "no test file for the changed code")
    return NotDone("tool", "StrykerJS did not start")
