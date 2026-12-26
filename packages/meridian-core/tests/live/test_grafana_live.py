"""The dashboard in a real Grafana, with measurements whose counts are known (docs/RUNBOOK.md, "The dashboard").

It calls no model. It runs only with MERIDIAN_GRAFANA_LIVE=1, and needs Docker:
`grafana/otel-lgtm` is Grafana's own image for tests, with its stores of metrics, traces and logs.
"""

import json
import os
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import pytest

OWN_GATE = True
pytestmark = pytest.mark.skipif(
    os.environ.get("MERIDIAN_GRAFANA_LIVE") != "1", reason="set MERIDIAN_GRAFANA_LIVE=1"
)
IMAGE = "grafana/otel-lgtm:0.44.0"
FILE = Path(__file__).resolve().parents[4] / "grafana/meridian.json"
NOW = int(time.time())
TRACE = "0ab67368bee37e0affbae04a1b125cea"  # the store of the traces gives it without its first 0
REPLAY_TRACE = "1ab67368bee37e0affbae04a1b125cea"
KIND = {"meridian.run.kind": "document"}
AREAS: dict[str, tuple[str, dict[str, str]]] = {
    "Requests": ("http.server.request.duration", {"http.route": "/documents"}),
    "Runs": ("gen_ai.invoke_agent.duration", {"gen_ai.operation.name": "invoke_workflow"} | KIND),
    "Agent turns": ("gen_ai.invoke_agent.duration", {"gen_ai.operation.name": "invoke_agent"}),
    "Tools": ("gen_ai.execute_tool.duration", {"gen_ai.tool.name": "search"}),
    "Database": ("db.client.operation.duration", {"db.operation.name": "SELECT"}),
    "GitHub/Plane": ("http.client.request.duration", {"server.address": "api.github.com"}),
}
#: The runs of an improvement, with counts of their own: (good calls, bad calls) of each start.
IMPROVEMENTS = {"Improvements": ("improvement", 1, 1), "Replays": ("replay", 40, 5)}
#: (step, text, case): how many scores, and their sum, since the start of `serve`, at three times.
type Scores = dict[tuple[str, str, str], tuple[int, float]]
#: At the first time both texts are equal: 0.4 on `one`, 0.1 on `two`. Only the number of replays differs.
EQUAL: Scores = {
    ("learn", "current", "one"): (2, 0.8), ("learn", "current", "two"): (1, 0.1),
    ("learn", "new", "one"): (1, 0.4), ("learn", "new", "two"): (4, 0.4),
}  # fmt: skip
SCORES: tuple[Scores, Scores, Scores] = (
    EQUAL,
    EQUAL | {("learn", "current", "one"): (3, 1.7), ("repeat", "new", "one"): (1, 1.0)},
    {
        ("final", "current", "one"): (1, 0.0),
        ("real", "v12", "prd"): (2, 1.2),
        ("real", "v12", "frd"): (1, 0.8),
        ("real", "v13", "prd"): (1, 0.5),
    },
)


def attributes(values: dict[str, str]) -> list[dict[str, Any]]:
    return [{"key": k, "value": {"stringValue": v}} for k, v in values.items()]


def resource(service: str, instance: str) -> dict[str, Any]:
    return {"attributes": attributes({"service.name": service, "service.instance.id": instance})}


def measurements(instance: str, at: int, good: int, bad: int, scores: Scores) -> dict[str, Any]:
    """The counters of one start of `serve` at a time: each good call took 0.5 s to 1 s, each bad one 5 s to 10 s."""

    def points_of(labels: dict[str, str], good: int, bad: int) -> list[dict[str, Any]]:
        return [
            {
                "attributes": attributes(labels | error),
                "timeUnixNano": str(at * 10**9),
                "count": str(count),
                "sum": count,
                "explicitBounds": [0.5, 1, 5, 10],
                "bucketCounts": [str(count if i == bucket else 0) for i in range(5)],
            }
            for error, count, bucket in (({}, good, 1), ({"error.type": "_OTHER"}, bad, 3))
            if count
        ]

    metrics = []
    for area, (name, labels) in AREAS.items():
        points = points_of(labels, good, bad)
        if area == "Runs":
            for kind, own_good, own_bad in IMPROVEMENTS.values():
                points += points_of(labels | {"meridian.run.kind": kind}, own_good, own_bad)
        histogram = {"aggregationTemporality": 2, "dataPoints": points}
        metrics.append({"name": name, "unit": "s", "histogram": histogram})
    score_points = [
        {
            "attributes": attributes(
                {
                    "meridian.improvement.step": step,
                    "meridian.improvement.text": text,
                    "meridian.improvement.case": case,
                }
            ),
            "timeUnixNano": str(at * 10**9),
            "count": str(count),
            "sum": total,
            "explicitBounds": [1],
            "bucketCounts": [str(count), "0"],
        }
        for (step, text, case), (count, total) in scores.items()
    ]
    histogram = {"aggregationTemporality": 2, "dataPoints": score_points}
    metrics.append({"name": "meridian.evaluation.score", "unit": "1", "histogram": histogram})
    scope = [{"metrics": metrics}]
    return {
        "resourceMetrics": [{"resource": resource("meridian", instance), "scopeMetrics": scope}]
    }


def prompts_in_use(instance: str) -> dict[str, Any]:
    points = [
        {
            "attributes": attributes(
                {
                    "gen_ai.prompt.name": name,
                    "meridian.prompt.version": version,
                    "meridian.prompt.hash": f"hash-{name}",
                }
            ),
            "timeUnixNano": str((NOW - 60) * 10**9),
            "asInt": "1",
        }
        for name, version in (("ste", "1"), ("review", "4"))
    ]
    metric = {"name": "meridian.prompt.info", "gauge": {"dataPoints": points}}
    scope = [{"metrics": [metric]}]
    return {
        "resourceMetrics": [{"resource": resource("meridian", instance), "scopeMetrics": scope}]
    }


def failed_run() -> tuple[dict[str, Any], dict[str, Any]]:
    """The trace of a failed run, and its log line; and the trace of a failed replay."""
    at = str((NOW - 1200) * 10**9)
    span = {
        "traceId": TRACE,
        "spanId": "b0f3010bc834e4db",
        "name": "run: describe",
        "kind": 1,
        "startTimeUnixNano": at,
        "endTimeUnixNano": str(int(at) + 10**9),
        "status": {"code": 2},
        "attributes": attributes(KIND),
    }
    replay = span | {
        "traceId": REPLAY_TRACE,
        "spanId": "b0f3010bc834e4dc",
        "name": "replay: learn-one",
        "attributes": attributes({"meridian.run.kind": "replay"}),
    }
    review = replay | {
        "spanId": "b0f3010bc834e4dd",
        "parentSpanId": replay["spanId"],
        "name": "run: review tdd",
    }
    line = {
        "timeUnixNano": at,
        "body": {"stringValue": "the run failed"},
        "attributes": attributes({"trace_id": TRACE}),
    }
    source = resource("meridian", "b")
    return (
        {
            "resourceSpans": [
                {"resource": source, "scopeSpans": [{"spans": [span, replay, review]}]}
            ]
        },
        {"resourceLogs": [{"resource": source, "scopeLogs": [{"logRecords": [line]}]}]},
    )


@pytest.fixture(scope="module")
def grafana() -> Iterator[httpx.Client]:
    name = f"meridian-grafana-test-{uuid4().hex[:8]}"
    ports = ("-p", "127.0.0.1::3000", "-p", "127.0.0.1::4318")

    def url(port: int) -> str:
        shown = subprocess.run(
            ["docker", "port", name, str(port)], check=True, capture_output=True, text=True
        )
        return "http://" + shown.stdout.split()[0]

    try:
        subprocess.run(["docker", "run", "-d", "--rm", "--name", name, *ports, IMAGE], check=True)
        with httpx.Client(base_url=url(3000), timeout=30) as client:
            wait_for(lambda: client.get("/api/health").status_code == 200)
            otlp = url(4318)
            # One start of `serve` with an error in its first minute; then the machine sleeps for
            # 20 minutes; then one more good call. A second start begins with an error.
            wait_for(
                lambda: (
                    httpx.post(
                        f"{otlp}/v1/metrics", json=measurements("a", NOW - 3000, 2, 1, SCORES[0])
                    )
                    .raise_for_status()
                    .is_success
                )
            )
            for body in (
                measurements("a", NOW - 1800, 3, 1, SCORES[1]),
                measurements("b", NOW - 1200, 0, 1, SCORES[2]),
                prompts_in_use("a"),
                prompts_in_use("b"),  # a new start: each prompt stays one line
            ):
                httpx.post(f"{otlp}/v1/metrics", json=body).raise_for_status()
            trace, line = failed_run()
            httpx.post(f"{otlp}/v1/traces", json=trace).raise_for_status()
            httpx.post(f"{otlp}/v1/logs", json=line).raise_for_status()
            board = json.loads(FILE.read_text(encoding="utf-8"))
            sent = client.post("/api/dashboards/db", json={"dashboard": board, "overwrite": True})
            assert sent.status_code == 200, sent.text
            # The stores work in batches; the traces come last.
            search = "/api/datasources/proxy/uid/tempo/api/search"
            window = {"q": "{status=error}", "start": NOW - 7200, "end": NOW}
            wait_for(lambda: len(client.get(search, params=window).json()["traces"]) == 2)
            yield client
    finally:
        subprocess.run(["docker", "stop", name], check=False, capture_output=True)


def wait_for(ready: Any) -> None:
    for _ in range(90):
        try:
            if ready():
                return
        except httpx.HTTPError:
            pass
        time.sleep(1)
    raise AssertionError("not ready in 90 s")


def panels(client: httpx.Client) -> list[dict[str, Any]]:
    board = client.get("/api/dashboards/uid/meridian").raise_for_status().json()["dashboard"]
    return [q for p in board["panels"] for q in [p, *p.get("panels", [])] if q.get("targets")]


def ask(
    client: httpx.Client, panel: dict[str, Any], minutes: int, trace: str = TRACE, step: int = 60
) -> Any:
    """The answers of Grafana to the queries of a panel over the last minutes, as the page asks them."""
    text = json.dumps(panel["targets"]).replace("${trace}", trace)
    for variable, uid in (("metrics", "prometheus"), ("traces", "tempo"), ("logs", "loki")):
        text = text.replace("${" + variable + "}", uid)
    queries = [q | {"intervalMs": step * 1000, "maxDataPoints": 400} for q in json.loads(text)]
    body = {"from": str((NOW - minutes * 60) * 1000), "to": str(NOW * 1000), "queries": queries}
    answer = client.post("/api/ds/query", json=body)
    results = answer.json()["results"]
    errors = [r["error"] for r in results.values() if "error" in r]
    assert (answer.status_code, errors) == (200, []), panel["title"]
    return results


def number(client: httpx.Client, title: str, minutes: int) -> float:
    [panel] = [p for p in panels(client) if p["title"] == title]
    [frame] = ask(client, panel, minutes)["A"]["frames"]
    return float(frame["data"]["values"][-1][-1])


@pytest.mark.parametrize("area", AREAS)
def test_the_top_line_counts_each_call_once(grafana: httpx.Client, area: str) -> None:
    def shown(minutes: int) -> tuple[float, float]:
        return number(grafana, f"{area}: successes", minutes), number(
            grafana, f"{area}: errors", minutes
        )

    assert shown(120) == (3, 2)  # both starts, with the error that each of them began with
    assert shown(40) == (1, 1)  # without what came before the machine slept
    assert 5 < number(grafana, f"{area}: 95% time", 120) <= 10


def test_an_improvement_and_its_replays_have_their_own_numbers(grafana: httpx.Client) -> None:
    by_title = {p["title"]: p for p in panels(grafana)}
    for area, (_, good, bad) in IMPROVEMENTS.items():
        results = ask(grafana, by_title[f"{area}: successes and errors"], 120)
        sums = {r: sum(v or 0 for v in results[r]["frames"][0]["data"]["values"][1]) for r in "AB"}
        assert sums == {"A": 2 * good, "B": 2 * bad}  # the two starts of `serve`
    [frame] = ask(grafana, by_title["Failed improvements and replays"], 120)["A"]["frames"]
    assert frame["data"]["values"][0] == [REPLAY_TRACE]


def test_the_score_is_the_average_of_each_step_of_the_graph(grafana: httpx.Client) -> None:
    by_title = {p["title"]: p for p in panels(grafana)}

    def lines(title: str) -> dict[str, list[Any]]:
        panel = by_title[title]
        step = 60 * int(panel["interval"].removesuffix("m"))
        frames = ask(grafana, panel, 120, step=step)["A"]["frames"]
        return {
            f["schema"]["fields"][1]["config"]["displayNameFromDS"]: [
                pytest.approx(v) for v in f["data"]["values"][1] if v is not None
            ]
            for f in frames
        }

    # each document counts the same; no score is no point, and a score of 0 is one
    assert lines("Evolution score") == {
        "learn: current": [0.25, 0.9], "learn: new": [0.25], "repeat: new": [1],
        "final: current": [0], "real: v12": [0.7], "real: v13": [0.5],
    }  # fmt: skip
    assert lines("Evolution score by document") == {
        "one: current": [0.4, 0.9, 0], "two: current": [0.1],
        "one: new": [0.4, 1], "two: new": [0.1],
    }  # fmt: skip


def test_each_prompt_in_use_is_one_line(grafana: httpx.Client) -> None:
    [table] = [p for p in panels(grafana) if p["title"] == "Prompts in use"]
    lines = [f["schema"]["fields"][1]["labels"] for f in ask(grafana, table, 120)["A"]["frames"]]
    columns = ("gen_ai_prompt_name", "meridian_prompt_version", "meridian_prompt_hash")
    assert sorted(tuple(line[c] for c in columns) for line in lines) == [
        ("review", "4", "hash-review"),
        ("ste", "1", "hash-ste"),
    ]


def test_no_panel_is_in_error(grafana: httpx.Client) -> None:
    all_panels = panels(grafana)
    assert len(all_panels) > 30
    for panel in all_panels:
        ask(grafana, panel, 120)


@pytest.mark.parametrize("step", [60, 300])
def test_a_graph_adds_up_to_the_number(grafana: httpx.Client, step: int) -> None:
    [graph] = [p for p in panels(grafana) if p["title"] == "Runs: successes and errors"]
    results = ask(grafana, graph, 120, step=step)
    sums = {r: sum(v or 0 for v in results[r]["frames"][0]["data"]["values"][1]) for r in "AB"}
    assert sums == {"A": 3, "B": 2}


def test_a_failed_run_leads_to_its_trace_and_its_log_line(grafana: httpx.Client) -> None:
    by_title = {p["title"]: p for p in panels(grafana)}
    [frame] = ask(grafana, by_title["Failed runs"], 120)["A"]["frames"]
    [trace] = frame["data"]["values"][0]
    assert trace == TRACE.lstrip("0")  # and no run of a replay
    [spans] = ask(grafana, by_title["The trace (click a start time in a list above)"], 120, trace)[
        "A"
    ]["frames"]
    assert "run: describe" in json.dumps(spans["data"])
    [lines] = ask(grafana, by_title["The log lines of the trace"], 120, trace)["A"]["frames"]
    assert "the run failed" in json.dumps(lines["data"])
