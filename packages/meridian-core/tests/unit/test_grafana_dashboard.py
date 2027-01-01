"""The dashboard file (grafana/meridian.json): portable, and each metric that it reads is documented."""

import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from metric_recorder import MetricRecorder

from meridian.application.assistants.prompt_metrics import measure_prompts
from meridian.application.assistants.prompts import active_prompts
from meridian.application.authoring.example_metrics import RESULT_OF_STATE, example_counted
from meridian.application.development.earlier_metrics import earlier_ended
from meridian.application.development.outside_metrics import outside_counted
from meridian.application.development.planted_metrics import planted_ended
from meridian.application.development.plantedbugs import Stats
from meridian.application.improvement.cases import control_cases
from meridian.application.improvement.score import ReviewScore
from meridian.application.improvement.telemetry import improvement_run, traced

DOCS = Path(__file__).resolve().parents[4] / "docs"
BOARD: dict[str, Any] = json.loads(
    (DOCS.parent / "grafana/meridian.json").read_text(encoding="utf-8")
)
UNITS = r"(?:_seconds|_bytes|_ratio)?(?:_total|_count|_bucket|_sum)?"


def panels() -> Iterator[dict[str, Any]]:
    for panel in BOARD["panels"]:
        yield panel
        yield from panel.get("panels", [])


def queries() -> list[tuple[str, str]]:
    return [(p["title"], t["expr"]) for p in panels() for t in p.get("targets", []) if "expr" in t]


def test_the_file_fits_each_grafana() -> None:
    ids = [panel["id"] for panel in panels()]
    assert len(ids) == len(set(ids))
    sources = re.findall(r'"uid": "([^"]*)"', json.dumps(BOARD))
    assert set(sources) == {"${metrics}", "${traces}", "${logs}", "meridian"}
    assert not re.search(r"grafana\.net|https?://", json.dumps(BOARD))


def test_the_trace_id_column_is_hidden() -> None:
    """The table ignores `custom.hideFrom` without `.viz`, and shows the column."""
    lists = [p for p in panels() if "traceIdHidden" in json.dumps(p) and p["type"] == "table"]
    assert lists
    for panel in lists:
        hidden = {
            override["matcher"]["options"]: prop["value"]
            for override in panel["fieldConfig"]["overrides"]
            for prop in override["properties"]
            if prop["id"] == "custom.hideFrom.viz"
        }
        assert hidden.get("/traceIdHidden/") is True, panel["title"]


def test_each_metric_is_in_the_runbook() -> None:
    runbook = (DOCS / "RUNBOOK.md").read_text(encoding="utf-8")
    documented = {n.replace(".", "_") for n in re.findall(r"`([a-z_]+(?:\.[a-z_]+)+)`", runbook)}
    used = {m for _, query in queries() for m in re.findall(r'(\w+)\{job="meridian"', query)}
    assert used
    unknown = {m for m in used if not any(re.fullmatch(d + UNITS, m) for d in documented)}
    assert unknown == set()


def test_each_attribute_is_in_the_runbook() -> None:
    runbook = (DOCS / "RUNBOOK.md").read_text(encoding="utf-8")
    # Those of a turn and a tool call are in the runbook of Tradewind.
    tradewind = {"gen_ai_request_model", "gen_ai_tool_name", "tradewind_end_reason"}
    documented = {n.replace(".", "_") for n in re.findall(r"`([a-z_]+(?:\.[a-z_]+)+)`", runbook)}
    metrics = [query for _, query in queries() if 'job="meridian"' in query]
    used = {name for q in metrics for name in re.findall(r"(\w+)(?:=~|!~|!=|=)\"", q)}
    used |= {n for q in metrics for by in re.findall(r"by \(([^)]*)\)", q) for n in by.split(", ")}
    assert used - documented - tradewind - {"job", "le", "state"} == set()


def test_a_counter_is_read_from_its_start() -> None:
    """`increase` misses what a new counter starts with, so the first error after a start."""
    counter = r"\w+_(?:total|count|bucket|sum)\{[^}]*\}"
    window = r"\$__(?:range|interval)"
    from_start = re.compile(
        rf"\(last_over_time\(({counter})\[({window})\]\)"
        rf" - \(last_over_time\(\1\[7d\] offset \2\) or last_over_time\(\1\[\2\]\) \* 0\)\)"
    )
    for title, query in queries():
        assert not re.search(r"\b(increase|rate|irate|delta)\(", query), title
        assert not re.search(counter, from_start.sub("", query)), title


def test_the_runs_of_an_improvement_have_panels_of_their_own() -> None:
    """The replays of one improvement are more than the real runs of a month."""
    counts = [(title, q) for title, q in queries() if "invoke_workflow" in q]
    assert counts
    for title, query in counts:
        kinds = set(re.findall(r'invoke_workflow",(meridian_run_kind[^,}]*)', query))
        area = title.partition(":")[0]
        assert kinds == {
            {
                "Runs": 'meridian_run_kind!~"improvement|replay"',
                "Improvements": 'meridian_run_kind="improvement"',
                "Replays": 'meridian_run_kind="replay"',
            }[area]
        }, title
        assert query.count("invoke_workflow") == query.count("meridian_run_kind"), title
    [failed] = [p["targets"][0]["query"] for p in panels() if p["title"] == "Failed runs"]
    assert 'span.meridian.run.kind != "replay"' in failed


def test_the_real_reviews_are_in_one_graph_of_the_score() -> None:
    """Their `case` is a document type; the other graph is for the control documents."""
    real = {title: 'meridian_improvement_step!="real"' not in q for title, q in queries()}
    assert real["Evolution score"] and not real["Evolution score by document"]
    [panel] = [p for p in panels() if p["title"] == "Evolution score"]
    [target] = panel["targets"]  # `real: v12` beside `learn: new`
    legend = "{{meridian_improvement_step}}: {{meridian_improvement_text}}"
    assert target["legendFormat"] == legend
    assert "compare it only with itself" in panel["description"]


async def test_the_score_and_the_prompts_are_read_by_the_names_that_the_code_makes(
    measured: MetricRecorder,
) -> None:
    async def review(*_: object) -> ReviewScore:
        return ReviewScore(0.5, 0, 0, 0, 0, 0, frozenset(), (), None)

    async with improvement_run(uuid4(), "review", {}):
        await traced(review)(control_cases()[0], {}, "repeat")
    measure_prompts(active_prompts)
    made: dict[str, set[str]] = {}
    sent, _ = measured.metrics()
    # Prometheus adds `_ratio` to a gauge with the unit 1, and not to a histogram
    assert sent["meridian.prompt.info"].unit == ""
    for name, metric in sent.items():
        [labels, *_] = [p.attributes or {} for p in metric.data.data_points]
        made[name.replace(".", "_")] = {label.replace(".", "_") for label in labels}

    expected = {
        "Evolution score": "meridian_evaluation_score",
        "Evolution score by document": "meridian_evaluation_score",
        "Prompts in use": "meridian_prompt_info",
    }
    found = {title: query for title, query in queries() if title in expected}
    assert found.keys() == expected.keys()
    for title, query in found.items():
        metric_name = expected[title]
        read = {re.sub("_(count|sum)$", "", m) for m in re.findall(r"(\w+)\{job=", query)}
        assert read == {metric_name}, title
        used = set(re.findall(r"(\w+)(?:=~|!~|!=|=)\"", query))
        used |= {n for by in re.findall(r"by \(([^)]*)\)", query) for n in by.split(", ")}
        assert used - {"job"} <= made[metric_name], title


def test_the_planted_bugs_are_read_by_the_names_that_the_code_makes(
    measured: MetricRecorder,
) -> None:
    planted_ended([Stats("python", True, None, 1, 1, 1, 1.0)])
    metric = measured.metrics()[0]["meridian.planted_bugs"]
    [first, *_] = list(metric.data.data_points)
    labels = {label.replace(".", "_") for label in first.attributes or {}}

    [query] = [q for title, q in queries() if title == "Planted bugs: caught and not caught"]
    assert set(re.findall(r"(\w+)\{job=", query)) == {"meridian_planted_bugs_total"}
    used = {n for by in re.findall(r"by \(([^)]*)\)", query) for n in by.split(", ")}
    assert used == {"meridian_result"} <= labels


def test_the_earlier_tests_are_read_by_the_names_that_the_code_makes(
    measured: MetricRecorder,
) -> None:
    results = {"held", "fails", "proves", "other_rule", "no_test", "no_answer"}
    earlier_ended(sorted(results))
    points = list(measured.metrics()[0]["meridian.earlier_tests"].data.data_points)
    assert {p.attributes["meridian.result"] for p in points if p.attributes} == results

    [panel] = [p for p in panels() if p["title"] == "Tests of earlier scenarios: results"]
    query = panel["targets"][0]["expr"]
    assert set(re.findall(r"(\w+)\{job=", query)) == {"meridian_earlier_tests_total"}
    assert re.findall(r"by \(([^)]*)\)", query) == ["meridian_result"]
    colored = {o["matcher"]["options"] for o in panel["fieldConfig"]["overrides"]}
    assert colored == results


def test_the_examples_are_read_by_the_names_that_the_code_makes(measured: MetricRecorder) -> None:
    results = {"raised", *RESULT_OF_STATE.values()}
    assert results == {"raised", "correct", "changed", "not_useful", "withdrawn"}
    for result in sorted(results):
        example_counted(result)
    points = list(measured.metrics()[0]["meridian.examples"].data.data_points)
    assert {p.attributes["meridian.result"] for p in points if p.attributes} == results

    [panel] = [p for p in panels() if p["title"] == "Surprising examples"]
    query = panel["targets"][0]["expr"]
    assert set(re.findall(r"(\w+)\{job=", query)) == {"meridian_examples_total"}
    assert re.findall(r"by \(([^)]*)\)", query) == ["meridian_result"]
    colored = {o["matcher"]["options"] for o in panel["fieldConfig"]["overrides"]}
    assert colored == results


def test_the_outside_problems_are_read_by_the_names_that_the_code_makes(
    measured: MetricRecorder,
) -> None:
    results: tuple[Literal["reported", "ticket", "dropped"], ...] = (
        "reported",
        "ticket",
        "dropped",
    )
    for result in results:
        outside_counted(result, "gate:semgrep")
    points = list(measured.metrics()[0]["meridian.outside_problems"].data.data_points)
    labels = {label.replace(".", "_") for p in points for label in p.attributes or {}}

    [panel] = [p for p in panels() if p["id"] == 70]
    query = panel["targets"][0]["expr"]
    assert set(re.findall(r"(\w+)\{job=", query)) == {"meridian_outside_problems_total"}
    used = {n for by in re.findall(r"by \(([^)]*)\)", query) for n in by.split(", ")}
    assert used == {"meridian_result", "meridian_source"} <= labels
