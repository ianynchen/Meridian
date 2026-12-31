"""The ports that a start command calls on this machine, and which of them is in use."""

import socket

import pytest

from meridian.application.development.portcheck import local_ports, used_port


@pytest.mark.parametrize(
    ("command", "ports"),
    [
        ("docker compose up --wait && curl -fsS http://localhost:8080/health", [8080]),
        ("(npm start & curl -fsS http://127.0.0.1:3000)", [3000]),
        ("curl 'http://[::1]:3000/a' && curl \"HTTP://LOCALHOST:8000?x=1\"", [3000, 8000]),
        ("curl http://0.0.0.0:5000/;curl http://localhost:5000/b", [5000]),
        ("curl http://localhost/ && curl https://localhost/a", [80, 443]),
        ("curl http://localhost && echo ok", [80]),
        ("curl http://localhost:$PORT/ http://localhost:${PORT:-3000}/", []),
        ("curl http://localhost:99999/ http://[::1/", []),
        ("curl https://example.com:3000/ http://localhost.example.com:3000/", []),
        ("docker compose up --build --wait", []),
        # `curl` needs no scheme; without one, only an address with a port is sure
        ("curl localhost:3000/health && curl -f 127.0.0.1:8080", [3000, 8080]),
        ("curl [::1]:3000 && app --bind=0.0.0.0:5000", [3000, 5000]),
        ("curl localhost && cat localhost/a && curl localhost:$PORT localhost:30$X", []),
        ("curl localhost:99999 my.localhost:3000 api-localhost:3000 10.127.0.0.1:80", []),
        ("curl https://example.com/?to=localhost:3000", []),
        # the value of a variable is no call
        ("OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318 npm start", []),
        ('NEXT_PUBLIC_API_URL="http://localhost:8000" npm run build', []),
        ("export A='x, http://localhost:1' B=localhost:2; (C=http://[::1]:3 npm start)", []),
        ("API=http://localhost:8000 npm start & curl --url=http://localhost:3100/?a=1", [3100]),
        ('curl "http://localhost:3100/?a=1&b=2"', [3100]),
    ],
)
def test_the_ports_of_the_local_addresses(command: str, ports: list[int]) -> None:
    assert local_ports(command) == ports


@pytest.mark.parametrize(
    ("family", "address"), [(socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")]
)
async def test_a_port_is_in_use_on_ipv4_or_on_ipv6(family: int, address: str) -> None:
    with socket.socket(family) as other:
        other.bind((address, 0))
        port = other.getsockname()[1]
        command = f"curl http://localhost:{port}/"
        assert await used_port(command) is None  # bound, but it takes no connection
        other.listen()
        assert await used_port(command) == port
    assert await used_port(command) is None


async def test_the_first_port_in_use_is_given() -> None:
    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        other.listen()
        port = other.getsockname()[1]
        assert await used_port(f"curl http://localhost:1/ http://localhost:{port}/") == port
