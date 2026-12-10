"""The git rules of a coding session: the agent commits only. Each command goes through
Tradewind's own mapping and rule evaluation, as a `Bash` call of the session does."""

import pytest
from tradewind.adapters.claude_backend import claude_builtin_action
from tradewind.domain.policy import PolicyResult, TurnVars, evaluate

from meridian.application.assistants.workspace import git_rules

TURN = TurnVars(mode="broker", engine_mode=None, shim_server=None, workspace="/w", result_tool=None)


def decide(command: str, base: str = "main") -> PolicyResult:
    action = claude_builtin_action("Bash", {"command": command}, cwd="/w", writable=())
    return evaluate(
        action, floor=[], caller=git_rules(base), defaults=[], mode_default="ask", turn=TURN
    )


@pytest.mark.parametrize(
    "command",
    [
        "git push",
        "git push origin HEAD",
        "git -C . push",
        "git -C 'a b' push",
        "git -c a=b push",
        'git -c user.name="A B" push',
        "git --no-pager --git-dir .git push",
        "cd x && git push",
        "cd x; git push",
        "cd x\ngit push",
        "(git push)",
        "git status | cat && git push 2>&1",
        'GIT_SSH_COMMAND="ssh -i k" git push',
        "env A=b git push",
        "if true; then git push; fi",
        "/usr/bin/git push",
        "command git push",
        "exec git push",
        "nohup git push &",
        "{ git push; }",
        "timeout 60 git rebase main",
        "timeout 1.5m git push",
        "if git merge x; then ls; fi",
        "if ! git merge x; then ls; fi",
        "while ! git push; do sleep 1; done",
        "cd x && \\\n  git push",
        "git \\\n  -C . \\\n  push",
        "git commit \\\n --amend",
        "git commit -m x \\\n  --amend",
        "git checkout \\\n  main",
        'git commit -m "feat: x" && git push',
        "git commit -m \"$(cat <<'EOF'\nfix: don't stop\nEOF\n)\" && git push",
        "git merge main",
        "git merge --abort",
        "git rebase main",
        "git rebase -i HEAD~2",
        "git reset --hard",
        "git reset --hard HEAD~1",
        "git reset HEAD~1 --hard",
        "git branch -d x",
        "git branch -D x",
        "git branch -fd x",
        "git branch --delete x",
        "git branch | grep x | xargs git branch -D",
        "git checkout main",
        "git checkout -f main",
        'git checkout "main"',
        "git checkout main && ls",
        "git switch main",
        "git commit --amend",
        'git commit -m "x" --amend',
        "git commit --amend --no-edit",
        "git config user.name x",
        "git config --global --list",
        "gh pr create",
        "cd x && gh pr merge 1",
        "GH_TOKEN=x gh api user",
    ],
)
def test_a_command_that_is_more_than_a_commit_is_refused_and_recorded(command: str) -> None:
    found = decide(command)
    assert found.outcome == "deny", command
    assert found.record
    # the rules do not parse a heredoc, so the reason gives the way out for a message
    assert found.reason.endswith(
        "If this is only text, write it to a file with Write and use `git commit -F`."
    )


@pytest.mark.parametrize(
    "command",
    [
        'git commit -m "push the button, then merge"',
        "git commit -m push",
        "git commit -m 'merge: rebase the config'",
        'git commit -m "tell the owner how to git push"',
        'git commit -m "say --amend and reset --hard"',
        "git commit -F - <<'EOF'\nfeat: x\n\npush and merge and config are words here\nEOF",
        "git stash push",
        "git merge-base main HEAD",
        "git log --merges",
        "git log main..HEAD",
        "git diff main",
        "git add push.py config/merge.toml",
        "git reset HEAD x",
        "git reset --soft HEAD~1",
        "git branch --list",
        "git branch --show-current",
        "git branch --sort -committerdate",
        "git branch new-branch",
        "git checkout -- file",
        "git checkout -- main",
        "git checkout main -- file",
        "git checkout main.py",
        "git checkout mainline",
        "git switch mainline",
        "git commit --allow-empty -m x",
        "grep -rn 'git push' docs",
        "ls .git/config",
        "echo high",
        "echo gh",
        "command -v gh",
        "command -v git",
        "if ! git diff --quiet; then git commit -m push; fi",
        "if ! git merge-base --is-ancestor main HEAD; then ls; fi",
        "while git status; do sleep 1; done",
        "timeout 60 git log --merges",
        "timeout 60 uv run pytest push",
        "{ git status; }",
        "git add a \\\n  gh",
        "git commit \\\n  -m 'push --amend'",
        "./gh-tool run",
        "uv run pytest -q && npm test",
    ],
)
def test_a_command_of_normal_work_goes_to_the_broker(command: str) -> None:
    assert decide(command).outcome == "ask", command


def test_the_base_branch_is_a_name_and_not_a_pattern() -> None:
    assert decide("git checkout release/1.0", "release/1.0").outcome == "deny"
    assert decide("git checkout release/1x0", "release/1.0").outcome == "ask"
    assert decide("git checkout main", "release/1.0").outcome == "ask"


@pytest.mark.parametrize(
    "part", ["git commit -m 'it\n", 'x = "a; git reset b" (c)\n', "-c ", "a \\\n "]
)
def test_a_long_command_is_decided_at_once(part: str) -> None:
    # Intent: an agent writes whole files with a heredoc; a rule must not hang on one.
    assert decide("cat > f <<'EOF'\ngit " + part * 2000).outcome == "ask"
