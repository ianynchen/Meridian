"""How pytest starts in a repo, for the planted bugs (MERIDIAN-240): as in the first proof command
that calls it, with the options that the repo needs and without the choice of the tests (pure but
for a look at the repo's files)."""

import re
import shlex
from collections.abc import Sequence
from pathlib import Path

#: The word that starts pytest: not `pytest-cov`, not `pytest.ini`, not the package of `--with`.
_PYTEST = re.compile(r"(?<!--with )(?<![\w.=-])pytest(?![\w./=-])")
_OPERATORS = "();<>|&"
#: The number of a redirect (`2>&1`), which is not a word of the command.
_REDIRECT = re.compile(r"(?<=\s)\d(?=[<>])")
#: A word that names tests, and so is not the value of the option before it.
_TESTS = re.compile(r"\.py$|::|(^|/)tests?/?$")
#: These choose tests, stop early or change the report; `--cache-clear` needs the plugin that the
#: step switches off.
_DROPPED = frozenset(
    {
        "--", "--exitfirst", "--lf", "--last-failed", "--ff", "--failed-first", "--nf",
        "--new-first", "--sw", "--stepwise", "--cache-clear", "--quiet", "--verbose",
        "--no-summary",
    }
)  # fmt: skip
_DROPPED_WITH_VALUE = frozenset({"--maxfail", "--deselect", "--ignore", "--ignore-glob"})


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
    """The options to keep, from the text after `pytest` up to the next shell operator. The list of
    the options with a value is not known (plugins add some), so a word after a kept option is its
    value unless it names tests."""
    kept: list[str] = []
    drop_next = takes_value = False
    for word in _words(_REDIRECT.sub("", rest)):
        if _is_operator(word):
            break
        if drop_next:
            drop_next = False
        elif not word.startswith("-"):
            if takes_value and not _TESTS.search(word):
                kept.append(word)
            takes_value = False
        else:
            option, drop_next = _option(word)
            kept += option
            takes_value = bool(option) and "=" not in word
    return kept


def _option(word: str) -> tuple[list[str], bool]:
    """What to keep of an option, and whether the next word is the value of a dropped one."""
    if word.startswith("--"):
        name, equals, _ = word.partition("=")
        if name in _DROPPED_WITH_VALUE:
            return [], not equals
        return ([] if name in _DROPPED else [word]), False
    letters = ""
    for i, letter in enumerate(word[1:], 1):
        if letter in "kmr":  # the rest of the word, or the next word, is its value
            return ([f"-{letters}"] if letters else []), i == len(word) - 1
        if letter in "copnW":
            letters += word[i:]
            break
        if letter not in "xqv":
            letters += letter
    return ([f"-{letters}"] if letters else []), False
