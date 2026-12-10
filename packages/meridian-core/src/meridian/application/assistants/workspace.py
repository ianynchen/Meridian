"""What a session with a `Workspace` can do: its tools, its environment and its git rules.

The rules are a second line of defence: the sandbox and the missing credentials come first.
They match the usual forms of a command and do not parse a shell."""

import re

from tradewind.domain.policy import Matcher, Rule

BUILTIN = ("Read", "Edit", "Write", "Glob", "Grep", "Bash")
#: `USER`: without it Claude Code does not find its sign-in (live check, 2026-12-10).
ENV_ALLOW = ("PATH", "HOME", "USER", "LANG", "LC_*", "TERM", "TZ", "TMPDIR")

_SPACE = r"(?:[ \t]|\\\n)+"  # a backslash at the end of a line continues the command
_QUOTED = r""""(?:[^"\\]|\\[\s\S])*"|'[^']*'"""
#: One argument; a quoted text is one unit, so a commit message is never read as options.
_ARG = rf"""(?:[^\s"'`;&|]|{_QUOTED})+"""
_WORDS = (
    r"env|time|xargs|command|exec|nohup|if|then|else|while|do|!|\{"
    rf"|timeout{_SPACE}\d[\w.]*"
)
#: The place of a command: the start, or after a separator, then assignments and small words.
_START = (
    rf"(?:^|[;&|(`]|(?<!\\)\n)(?:{_SPACE})?"
    rf"(?:(?:\w+=(?:{_ARG})?|{_WORDS}){_SPACE})*(?:[\w.~/-]*/)?"
)
#: Atomic options: `-c x` has one reading, so a long command cannot make the search explode.
_GIT = (
    rf"{_START}git"
    rf"(?:{_SPACE}(?>-[Cc]{_SPACE}{_ARG}|--(?:git-dir|work-tree|namespace){_SPACE}{_ARG}|-{_ARG}))*"
    rf"{_SPACE}"
)
_END = r"(?![\w-])"
_ONLY_TEXT = "If this is only text, write it to a file with Write and use `git commit -F`."


def _with(option: str) -> str:
    """Any arguments, then `option`."""
    return rf"(?:{_SPACE}{_ARG})*?{_SPACE}{option}{_END}"


def git_rules(base_branch: str) -> list[Rule]:
    """The deny rules of a run that only commits, each recorded and with the reason that the
    agent reads. `base_branch` is the branch that the run must not check out."""
    # `checkout <base> -- <file>` takes a file from the base and stays on the branch
    base = (
        rf"(?:checkout|switch)(?:{_SPACE}-(?!-\s)(?:{_ARG})?)*"
        rf"{_SPACE}[\"']?{re.escape(base_branch)}[\"']?(?![^\s;&|)`])(?!{_SPACE}--\s)"
    )
    denied = [
        ("push", rf"{_GIT}push{_END}", "Do not push: commit only. Meridian pushes the branch."),
        ("merge", rf"{_GIT}merge{_END}", "Do not merge: commit only, on the branch of the run."),
        ("rebase", rf"{_GIT}rebase{_END}", "Do not rebase: add a new commit."),
        (
            "reset-hard",
            rf"{_GIT}reset{_with('--hard')}",
            "Do not reset with --hard: it can lose work. Use git revert or git restore.",
        ),
        (
            "branch-delete",
            rf"{_GIT}branch{_with('(?:-[fqrv]*[dD][fqrv]*|--delete)')}",
            "Do not delete a branch.",
        ),
        (
            "base-branch",
            rf"{_GIT}{base}",
            f"Do not check out {base_branch}: stay on the branch of the run.",
        ),
        ("amend", rf"{_GIT}commit{_with('--amend')}", "Do not amend: add a new commit."),
        ("config", rf"{_GIT}config{_END}", "Do not use git config: Meridian sets it."),
        ("gh", rf"{_START}gh(?![^\s;&|)`])", "Do not use gh: Meridian works with GitHub."),
    ]
    return [
        Rule(f"code-{name}", "shell", {"command": Matcher("regex", pattern)}, "deny", True,
             reason=f"{reason} {_ONLY_TEXT}")
        for name, pattern, reason in denied
    ]  # fmt: skip
