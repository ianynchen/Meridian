"""`meridian serve` as a real process: a dead telemetry address holds back neither a request nor
the stop. Its database is the test database, with schemas of its own."""

import os
import re
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest

#: The real command, with two changes: the schemas of the test, because `serve` has fixed names,
#: and one agent span, because no agent runs. The request makes the span of the system address.
SERVE = """
import sys
from functools import partial
from opentelemetry import trace
from meridian.adapters.cli import main, serve
from meridian.application.assistants.agent_span import AGENT_SPANS

config, meridian, binnacle = sys.argv[1:]
real = partial(serve._serve, schema_name=meridian, binnacle_schema=binnacle)

async def with_a_span(*args, **options):
    trace.get_tracer(AGENT_SPANS).start_span("run").end()
    await real(*args, **options)

serve._serve = with_a_span
sys.exit(main(["serve", "--config", config, "--port", "0"]))
"""
SYSTEM, AGENTS = "/v1/traces", "/api/public/otel/v1/traces"


@pytest.fixture
def refusing() -> str:
    """An address where nothing listens: its port was free a moment ago."""
    with socket.create_server(("127.0.0.1", 0)) as server:
        return f"http://127.0.0.1:{server.getsockname()[1]}"


@pytest.fixture
def silent() -> Iterator[str]:
    """An address that accepts and never answers."""
    with socket.create_server(("127.0.0.1", 0)) as server:
        yield f"http://127.0.0.1:{server.getsockname()[1]}"


def wait_for_url(process: subprocess.Popen[bytes], log: Path) -> str:
    deadline = time.monotonic() + 60
    while process.poll() is None and time.monotonic() < deadline:
        if found := re.search(r"Uvicorn running on (http://\S+)", log.read_text()):
            return found[1]
        time.sleep(0.05)
    pytest.fail(f"serve did not start:\n{log.read_text()}")


@pytest.mark.parametrize("address", ["none", "refuses", "never answers"])
def test_serve_answers_and_stops_with_no_address_and_with_a_dead_one(
    test_dsn: str,
    scratch_schema: str,
    binnacle_schema: str,
    tmp_path: Path,
    refusing: str,
    silent: str,
    address: str,
) -> None:
    config, log = tmp_path / "meridian.toml", tmp_path / "serve.log"
    config.write_text(
        f'dsn = "{test_dsn}"\noperator = "human:tester"\nscratch_dir = "{tmp_path / "scratch"}"\n'
        '[agents.profiles.default]\nbackend = "claude"\nmodel = "m"\n'
        '[agents.verbs]\ndefault = "default"\n'
    )
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path)}  # not the settings of the machine
    url = {"none": "", "refuses": refusing, "never answers": silent}[address]
    if url:
        env |= {
            "OTEL_EXPORTER_OTLP_ENDPOINT": url,
            "LANGFUSE_BASE_URL": url,
            "LANGFUSE_PUBLIC_KEY": "pk-lf-1",
            "LANGFUSE_SECRET_KEY": "sk-lf-s3cret",
            "OTEL_BSP_SCHEDULE_DELAY": "600000",  # ms: each span waits until the stop
        }
    if address == "refuses":  # no time for a second try. LangFuse has its own 10 s
        env["OTEL_EXPORTER_OTLP_TIMEOUT"] = "0.5"
    command = [sys.executable, "-c", SERVE, str(config), scratch_schema, binnacle_schema]
    with log.open("wb") as out:
        process = subprocess.Popen(command, env=env, cwd=tmp_path, stdout=out, stderr=out)
    try:
        assert httpx.get(wait_for_url(process, log) + "/health").status_code == 200
        started = time.monotonic()
        process.send_signal(signal.SIGTERM)
        assert process.wait(30) == 0
        assert time.monotonic() - started < 5
    finally:
        process.kill()
        process.wait()

    lines = log.read_text()
    [start] = re.findall(r"Telemetry: (.*)", lines)
    # the number of spans of the request is FastAPI's own
    lost = re.sub(r": \d+ spans", ": N spans", "\n".join(re.findall(r"WARNING:.*", lines)))
    if url:
        assert start == (
            f"system traces to {url}{SYSTEM} (text: no, logs: no);"
            f" agent traces to {url}{AGENTS} (text: no)"
        )
        # each line says that a span waited for this address
        late = "not all were sent before the stop"
        assert set(lost.splitlines()) == {
            "WARNING:meridian.adapters.cli.trace_export:"
            "system traces: N spans were not sent (no answer)"
            if address == "refuses"
            else f"WARNING:meridian.adapters.cli.telemetry:system traces: {late}",
            f"WARNING:meridian.adapters.cli.telemetry:agent traces: {late}",
        }
    else:
        assert (start, lost) == ("off", "")
    assert "s3cret" not in lines and "Traceback" not in lines
