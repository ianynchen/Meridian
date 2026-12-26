"""The dashboard file (grafana/meridian.json): portable, and each metric that it reads is documented."""

import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

DOCS = Path(__file__).resolve().parents[4] / "docs"
BOARD: dict[str, Any] = json.loads(
    (DOCS.parent / "grafana/meridian.json").read_text(encoding="utf-8")
)
UNITS = r"(?:_seconds|_bytes|_ratio)?(?:_count|_bucket)?"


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
    counter = r"\w+_(?:count|bucket)\{[^}]*\}"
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
