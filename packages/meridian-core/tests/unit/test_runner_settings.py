"""The switches and limits of the runs are one object, `RunnerSettings` (MERIDIAN-215)."""

import dataclasses
import inspect

import pytest

from meridian.application.assistants.budget import DEFAULT_PROMPT_CHARS, DEFAULT_READ_CHARS
from meridian.application.assistants.passes import _Passes
from meridian.application.assistants.research_check import _ResearchChecks
from meridian.application.assistants.research_run import _ResearchRuns
from meridian.application.assistants.review import _ReviewRuns
from meridian.application.assistants.revise import _ReviseRuns
from meridian.application.assistants.runner import DraftRunner
from meridian.application.assistants.sessions import _Sessions
from meridian.application.assistants.settings import RunnerSettings
from meridian.application.assistants.system_review import _SystemReviewRuns


def test_the_defaults_are_the_defaults_of_today():
    s = RunnerSettings()
    assert (s.web_lookups, s.consistency_pass, s.research_skip) == (False, True, "ask")
    assert (s.rating_pass, s.explain_pass, s.completeness_pass, s.owner_brief_pass) == (
        False,
        False,
        False,
        False,
    )
    assert s.appraisal is True
    assert (s.prompt_chars, s.read_chars) == (DEFAULT_PROMPT_CHARS, DEFAULT_READ_CHARS)
    assert (dict(s.source_refs), dict(s.limits)) == ({}, {})


def test_the_settings_are_frozen():
    with pytest.raises(dataclasses.FrozenInstanceError):
        RunnerSettings().web_lookups = True  # type: ignore[misc]


def test_the_runner_has_no_switch_or_limit_as_a_parameter():
    names = list(inspect.signature(DraftRunner.__init__).parameters)
    assert names == [
        "self",
        "service",
        "declaration",
        "engine",
        "sources",
        "sweep",
        "settings",
        "systems_text",
        "scopes",
        "awaiting",
        "decisions",
        "appraisals",
        "on_judged",
        "project_system",
        "component_repos",
    ]


def test_a_run_class_has_no_switch_or_limit_as_a_parameter():
    fields = {f.name for f in dataclasses.fields(RunnerSettings)}
    for cls in (
        _Passes,
        _Sessions,
        _ReviewRuns,
        _ReviseRuns,
        _ResearchRuns,
        _ResearchChecks,
        _SystemReviewRuns,
    ):
        assert not fields & set(inspect.signature(cls.__init__).parameters), cls.__name__
