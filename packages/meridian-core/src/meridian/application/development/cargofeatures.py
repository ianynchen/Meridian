"""The features of a Rust repo for the planted bugs (MERIDIAN-267): those of the proof commands. A
test behind a feature, for example `#![cfg(feature = "full")]`, does not run without it."""

import json
import re
import shlex
from collections.abc import Iterator, Sequence
from itertools import groupby, takewhile
from pathlib import PurePosixPath

from meridian.application.development.plantedbugs import Bench, NotDone

_TESTS = frozenset({"test", "t", "nextest"})
_FEATURE = re.compile(r"(?:\w[\w-]*/)?\w[\w+.-]*")


async def feature_options(bench: Bench, run: int, workspace: PurePosixPath) -> list[str]:
    """The options for cargo in this workspace. A feature that none of its packages has would stop
    cargo, so it is left out: the command can be for another workspace."""
    commands = [_options(words) for words in _cargo_tests(bench.proof_commands)]
    # the union: a command with the default features needs them
    options = [
        *(["--all-features"] if any("--all-features" in x for x in commands) else []),
        *(["--no-default-features"] if commands and all("--no-default-features" in x for x in commands) else []),
    ]  # fmt: skip
    asked = {x for command in commands for x in command if not x.startswith("--")}
    if not asked:
        return options
    file = f"metadata-{run}.json"
    code, _ = await bench.shell(
        f"cd {shlex.quote(str(bench.repo / workspace))} &&"
        f" cargo metadata --no-deps --format-version 1 > {shlex.quote(str(bench.out / file))}",
        bench.deadline,
    )
    if code:  # the tool gives the reason
        return options
    try:
        packages = json.loads(bench.read(file))["packages"]
        known = [(str(p["name"]), str(f)) for p in packages for f in p["features"]]
    except (ValueError, KeyError, TypeError, RecursionError):
        raise NotDone("report", "the list of the packages cannot be read") from None
    # with the package: without it, cargo looks only at the root package of an older workspace
    if names := sorted(f"{p}/{f}" for p, f in known if f in asked or f"{p}/{f}" in asked):
        options.append(f"--features={','.join(names)}")
    return options


def _cargo_tests(commands: Sequence[str]) -> Iterator[list[str]]:
    """The words after `cargo` of each command that runs its tests, up to those of the tests."""
    for command in commands:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        lexer.commenters = ""
        try:
            words = list(lexer)
        except ValueError:  # an open quote
            continue
        for is_operator, group in groupby(words, key=lambda w: bool(w) and not w.strip("();<>|&")):
            part = list(group)
            names = [PurePosixPath(w).name for w in part]
            if is_operator or "cargo" not in names:
                continue
            after = list(takewhile(lambda w: w != "--", part[names.index("cargo") + 1 :]))
            if _TESTS.intersection(after):
                yield after


def _options(words: Sequence[str]) -> set[str]:
    """The names of the features, and the two options with no name."""
    found = set()
    rest = iter(words)
    for word in rest:
        if word in ("--all-features", "--no-default-features"):
            found.add(word)
        elif word == "--features" or word.startswith(("--features=", "-F")):
            value = word.removeprefix("--features").removeprefix("-F").removeprefix("=")
            names = re.split(r"[\s,]+", value or next(rest, ""))
            found |= {x for x in names if _FEATURE.fullmatch(x)}
    return found
