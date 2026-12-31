"""The ports that a start command calls on this machine, and which of them is in use."""

import asyncio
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
    server = await asyncio.start_server(lambda _, writer: writer.close(), "127.0.0.1", 0)
    async with server:
        port = server.sockets[0].getsockname()[1]
        assert await used_port(f"curl http://localhost:1/ http://localhost:{port}/") == port
