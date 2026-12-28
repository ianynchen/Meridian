"""What a run asks of `AppTests`: the request file and the test product (`.xctestrun`). Code that
nobody trusts writes both, also while Meridian reads them. So no link below the run folder is
followed, a size is checked before a file is read, and only the values that were read count."""

import contextlib
import os
import plistlib
import re
import stat
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

REQUEST_BYTES = 4096
_PRODUCT_BYTES = 4_000_000
#: TARGET, TARGET/CLASS or TARGET/CLASS/METHOD.
_ONLY = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*(/[A-Za-z0-9_.-]+){0,2}")
_FOLDER = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW

type Platform = Literal["ios", "mac"]
_PLATFORMS: dict[str, Platform] = {"ios": "ios", "mac": "mac"}


class Refused(Exception):
    """The request starts nothing. The message is one line for the one who asked."""


@dataclass(frozen=True)
class Request:
    platform: Platform
    build: str
    only: tuple[str, ...]


@dataclass(frozen=True)
class Product:
    """`folder` is an open folder: `remove` works on it, also when its path now leads elsewhere."""

    path: Path
    folder: int
    ui_targets: tuple[str, ...]
    only_ui: bool

    def remove(self) -> None:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(self.path.name, dir_fd=self.folder)


@contextlib.contextmanager
def folder_below(root: Path, parts: Sequence[str]) -> Iterator[int]:
    """The open folder `root/<parts>`. An OSError when one of the parts is a link."""
    fd = os.open(root, _FOLDER)
    try:
        for part in parts:
            below = os.open(part, _FOLDER, dir_fd=fd)
            os.close(fd)
            fd = below
        yield fd
    finally:
        os.close(fd)


def _read(name: str, folder: int, most: int) -> bytes:
    # a pipe does not block
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    with os.fdopen(fd, "rb") as file:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError("not a plain file")
        data = file.read(most + 1)  # the file can grow after a look at its size
    if len(data) > most:
        raise OSError("too large")
    return data


def read_request(name: str, folder: int) -> Request:
    """The lines of a request: the platform, the full path of the build folder, then one line for
    each `--only`."""
    try:
        lines = _read(name, folder, REQUEST_BYTES).decode().removesuffix("\n").split("\n")
    except (OSError, UnicodeDecodeError):
        raise Refused(
            f"the request cannot be read: it must be a text of at most {REQUEST_BYTES} bytes"
        ) from None
    platform, build, *only = [*lines, ""] if len(lines) == 1 else lines
    if platform not in _PLATFORMS:
        raise Refused("--platform must be ios or mac")
    if not all(_ONLY.fullmatch(x) for x in only):
        raise Refused(
            "--only must be TARGET, TARGET/CLASS or TARGET/CLASS/METHOD, with only letters, digits,"
            " `_`, `.` and `-` in a name"
        )
    return Request(_PLATFORMS[platform], build, tuple(only))


def _targets(data: bytes) -> list[tuple[str, bool]]:
    """Each test target of a `.xctestrun`, and if it is a UI test target."""
    content = plistlib.loads(data)
    if "TestConfigurations" in content:  # format version 2
        found = [(None, t) for c in content["TestConfigurations"] for t in c["TestTargets"]]
    else:
        found = [(k, t) for k, t in content.items() if not k.startswith("__")]
    return [
        (
            str(t.get("BlueprintName") or key),
            bool(t.get("IsUITestBundle") or "UITargetAppPath" in t),
        )
        for key, t in found
    ]


@contextlib.contextmanager
def open_product(root: Path, build: str) -> Iterator[Product]:
    """The one `.xctestrun` of the build folder, which must be in the run folder `root`."""
    real, asked = Path(os.path.realpath(root)), Path(build)
    base = next((x for x in (real, root) if asked.is_relative_to(x)), None)
    if base is None or ".." in asked.parts or "\0" in build:
        raise Refused("the build folder must be in the run folder")
    parts = (*asked.relative_to(base).parts, "Build", "Products")
    with contextlib.ExitStack() as stack:
        try:
            folder = stack.enter_context(folder_below(root, parts))
            names = [x for x in os.listdir(folder) if x.endswith(".xctestrun")]
        except OSError:
            raise Refused(
                "the build folder has no Build/Products: build for testing first"
            ) from None
        if len(names) != 1:
            raise Refused(
                f"Build/Products has {len(names)} .xctestrun files, not one: build for testing again"
                " (Meridian removes the file after its tests)"
            )
        try:
            targets = _targets(_read(names[0], folder, _PRODUCT_BYTES))
        except Exception:  # noqa: BLE001 - each error of the parser or of a strange content
            raise Refused("the .xctestrun file cannot be read") from None
        ui = tuple(dict.fromkeys(name for name, is_ui in targets if is_ui))
        yield Product(
            path=real.joinpath(*parts, names[0]),
            folder=folder,
            ui_targets=ui,
            only_ui=bool(targets) and all(is_ui for _, is_ui in targets),
        )
