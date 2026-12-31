"""Whether another program already uses a port that a start command calls (MERIDIAN-293): the command
would read the answer of that program, and an app that does not start would look good."""

import asyncio
import re
from urllib.parse import urlsplit

#: A value that the shell gives to a variable: the command does not call an address in it.
_VALUE = re.compile(
    r"""(?<![^\s;&|('"`])[A-Za-z_]\w*=(?:"[^"]*"|'[^']*'|[^\s;&|()<>'"`])*""",
)
#: A whole address, or a local one with a port and no scheme, which `curl` accepts too.
_URL = re.compile(
    r"""https?://[^\s'"`;|&()<>]+"""
    r"""|(?<![\w./:@-])(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\]):\d+(?![\w$])""",
    re.IGNORECASE,
)
_LOCAL = {"localhost", "127.0.0.1", "::1", "0.0.0.0"}
_DEFAULT = {"http": 80, "https": 443}
_SECONDS = 1.0


def local_ports(command: str) -> list[int]:
    """The port of each address of this machine that `command` calls, each one time. An address
    whose port is a variable of the shell gives none."""
    found = []
    for text in _URL.findall(_VALUE.sub(" ", command)):
        try:
            url = urlsplit(text if "://" in text else f"http://{text}")
            port = url.port or _DEFAULT[url.scheme]
        except ValueError:  # `$PORT`, or no address
            continue
        if url.hostname in _LOCAL:
            found.append(port)
    return list(dict.fromkeys(found))


async def used_port(command: str) -> int | None:
    """The first of `local_ports` where a program takes a connection now."""
    for port in local_ports(command):
        if await _answers("127.0.0.1", port) or await _answers("::1", port):
            return port
    return None


async def _answers(host: str, port: int) -> bool:
    try:
        async with asyncio.timeout(_SECONDS):
            _, writer = await asyncio.open_connection(host, port)
    except OSError:  # also the time-out
        return False
    writer.close()
    return True
