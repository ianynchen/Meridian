"""Which functions of a Rust workspace are in the build of its tests (MERIDIAN-267). cargo-mutants
plants bugs also in code that a `#[cfg(...)]` leaves out, for example that of another system, and
no test can catch those. The compiler answers: a `compile_error!` in such a function gives no error."""

import re
import shlex
from collections.abc import Collection, Mapping, Sequence
from itertools import count
from pathlib import PurePosixPath

from meridian.application.development.plantedbugs import Bench, NotDone

#: The place after the last brace of a function: its file, the line and the column, from 1.
type End = tuple[str, int, int]

_ANSWER = re.compile(r'"message":"planted-bugs-(\d+)"')


async def not_in_build(
    bench: Bench,
    run: int,
    workspace: PurePosixPath,
    sources: Mapping[str, str],
    functions: Collection[End],
    features: Sequence[str],
) -> tuple[set[End], bool]:
    """The functions that no build of the tests names, and False when the build failed for another
    reason, so that they can be in it. The clone is at its head before and after each build."""
    left = {str(i): end for i, end in enumerate(sorted(functions))}
    build = ["cargo", "build", "--workspace", "--tests", "--keep-going", "--message-format=json"]
    build += features
    # an error in one package stops those that depend on it: without the marks that gave an
    # error, the next build comes further
    for n in count():
        if not left:
            break
        copies = []
        for i, path in enumerate(sorted({path for path, _, _ in left.values()})):
            marks = {mark: end for mark, end in left.items() if end[0] == path}
            name = f"marked-{run}-{n}-{i}.rs"
            bench.write(name, _marked(sources[path], marks))
            # in the sandbox: a test can put a link in place of the file
            pair = (str(bench.out / name), str(bench.repo / path))
            copies.append(f"cp {shlex.join(pair)}")
        answers = f"build-{run}-{n}.json"
        try:
            # `build` and not `check`: it uses what the tests built
            code, _ = await bench.shell(
                f"cd {shlex.quote(str(bench.repo / workspace))} && git checkout -q HEAD -- . &&"
                f" {' && '.join(copies)} &&"
                f" {shlex.join(build)}"
                f" > {shlex.quote(str(bench.out / answers))}; code=$?;"
                " git checkout -q HEAD -- .; exit $code",
                bench.deadline,
            )
            found = left.keys() & set(_ANSWER.findall(bench.read(answers)))
        except (NotDone, TimeoutError):
            return set(left.values()), False
        if not found:
            return set(left.values()), code == 0
        left = {mark: end for mark, end in left.items() if mark not in found}
    return set(), True


def _marked(source: str, marks: Mapping[str, End]) -> str:
    lines = source.split("\n")
    # from the end, so that the other places stay right; on a new line, because of a comment
    for mark, (_, line, column) in sorted(marks.items(), key=lambda x: x[1], reverse=True):
        text, at = lines[line - 1], column - 2
        lines[line - 1] = f'{text[:at]}\n; compile_error!("planted-bugs-{mark}"); {text[at:]}'
    return "\n".join(lines)
