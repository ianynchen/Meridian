"""The metric of the prompts that are in use (MERIDIAN-259)."""

import logging
from collections.abc import Iterator
from importlib.resources import files
from typing import Any

import pytest
from metric_recorder import MetricRecorder
from opentelemetry import metrics

from meridian.application.assistants import prompts
from meridian.application.assistants.prompt_metrics import measure_prompts
from meridian.application.assistants.prompts import (
    REVIEW_PARTS,
    ActivePrompt,
    active_prompts,
    part_texts,
    review_system,
    texts_under_test,
    use_version,
)


def series(measured: MetricRecorder) -> list[Any]:
    return list(measured.metrics()[0]["meridian.prompt.info"].data.data_points)


def test_each_active_prompt_is_one_series(measured: MetricRecorder) -> None:
    active = [ActivePrompt("a", 1, "aaa"), ActivePrompt("b", 2, "bbb")]
    measure_prompts(lambda: active)
    for _ in range(2):  # each read asks again
        assert [(p.value, p.attributes) for p in series(measured)] == [
            (
                1,
                {
                    "gen_ai.prompt.name": p.name,
                    "meridian.prompt.version": p.version,
                    "meridian.prompt.hash": p.digest,
                },
            )
            for p in active
        ]
        active = [ActivePrompt("a", 2, "ccc")]


def test_the_active_prompts_are_all_files() -> None:
    names = {f.name for f in files(prompts.__name__).iterdir() if f.name.endswith(".md")}
    found = active_prompts()
    assert len(found) == len(names) and {f"{p.name}.md" for p in found} == names
    assert all(p.version >= 1 and len(p.digest) == 12 for p in found)


def test_a_text_under_test_is_not_in_use(measured: MetricRecorder) -> None:
    measure_prompts(active_prompts)
    before = [p.attributes for p in series(measured)]
    with texts_under_test({"review-find.md": "MARKER"}):
        assert "MARKER" in review_system()
        assert [p.attributes for p in series(measured)] == before


def test_a_stored_version_is_in_use_with_its_number(measured: MetricRecorder) -> None:
    def versions() -> dict[str, int]:
        found = [p.attributes for p in series(measured)]
        return {a["gen_ai.prompt.name"]: a["meridian.prompt.version"] for a in found}

    measure_prompts(active_prompts)
    files_in_use = versions()
    use_version(part_texts(REVIEW_PARTS) | {"review-find.md": "New."}, 99)
    assert versions() == files_in_use | {"review-find": 99}


def test_no_sdk_no_metric() -> None:
    def active() -> Iterator[ActivePrompt]:
        raise AssertionError("nothing reads the prompts")

    measure_prompts(active)


def test_an_error_of_the_metric_does_not_reach_the_start(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def fails(*_: object) -> None:
        raise RuntimeError("MARKER")

    monkeypatch.setattr(metrics, "get_meter", fails)
    measure_prompts(active_prompts)
    [line] = caplog.records
    assert line.levelno == logging.WARNING and "MARKER" not in caplog.text
