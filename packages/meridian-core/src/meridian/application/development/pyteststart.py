"""How pytest starts in a repo, for the planted bugs (MERIDIAN-240): as in the first proof command
that calls it, with the options that the repo needs and without the choice of the tests (pure but
for a look at the repo's files)."""

import re
import shlex
from collections.abc import Sequence
from itertools import takewhile
from pathlib import Path

#: The word that starts pytest: not `pytest-cov`, not `pytest.ini`, not the package of `--with`.
_PYTEST = re.compile(r"(?<!--with )(?<![\w.=-])pytest(?![\w./=-])")
_OPERATORS = "();<>|&"
#: Only options that a repo can need to run its tests are kept: a list, because a word after an
#: unknown option can be its value or a path.
_FLAGS = frozenset({"--no-cov", "--reuse-db", "--nomigrations", "--no-migrations"})
_SHORT = ("-c", "-p", "-o", "-W")
_WITH_VALUE = frozenset(
    {
        *_SHORT, "--config-file", "--override-ini", "--pythonwarnings", "--rootdir",
        "--confcutdir", "--import-mode", "--ds", "--dc",
    }
)  # fmt: skip
#: Not kept as `--name=value`: these choose tests, stop early, or change the report or the coverage.
_LEFT_OUT = re.compile(
    r"--(maxfail|deselect|ignore|ignore-glob|cov|cov-.*|junit-?xml|junit-?prefix|color"
    r"|code-highlight|tb|durations|durations-min|verbosity|show-capture|pastebin|report-log"
    r"|last-failed-no-failures|lfnf)"
)


def pytest_start(commands: Sequence[str], repo: Path) -> str:
    """The shell text that starts pytest with its options: a test file can follow it."""
    for command in commands:
        if (m := _PYTEST.search(command)) and _is_whole(command[: m.end()]):
            try:
                options = _options(command[m.end() :])
            except ValueError:  # an open quote
                continue
            return " ".join([command[: m.end()], *map(shlex.quote, options)])
    if (repo / "uv.lock").is_file():
        return "uv run pytest"
    if (repo / ".venv/bin/python").exists():
        return ".venv/bin/python -m pytest"
    return "python -m pytest"


def _words(text: str) -> list[str]:
    lexer = shlex.shlex(text, posix=True, punctuation_chars=_OPERATORS)
    lexer.whitespace_split = True
    lexer.commenters = ""
    return list(lexer)


def _is_operator(word: str) -> bool:
    return bool(word) and not word.strip(_OPERATORS)


def _is_whole(start: str) -> bool:
    """Whether the text has no open quote and no open bracket."""
    try:
        words = _words(start)
    except ValueError:
        return False
    signs = "".join(w for w in words if _is_operator(w) or w in ("{", "}"))
    return signs.count("(") == signs.count(")") and signs.count("{") == signs.count("}")


def _options(rest: str) -> list[str]:
    """The options to keep, from the text after `pytest` up to the next shell operator."""
    kept: list[str] = []
    words = takewhile(lambda w: not _is_operator(w), _words(rest))
    for word in words:
        name, equals, _ = word.partition("=")
        if word in _WITH_VALUE:
            if value := next(words, ""):
                kept += [word, value]
        elif (
            word in _FLAGS
            or word.startswith(_SHORT)  # `-cX`
            or (name.startswith("--") and equals and not _LEFT_OUT.fullmatch(name))
        ):
            kept.append(word)
    return kept
