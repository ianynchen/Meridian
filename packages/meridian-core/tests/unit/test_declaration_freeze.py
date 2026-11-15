"""The declaration freeze (document-model-declaration §3, owed by the storage piece).

A merged declaration version is frozen: a stored revision is read under the rules it was
written with, so a shipped `v<N>.yaml` below the highest version never changes. A change
is a new `v<N+1>.yaml`. Editing `v1.yaml` stays free until a v2 exists.
"""

import hashlib
from importlib import resources

from meridian.application.docmodel import available_versions

# sha256 of each version's bytes, recorded when that version stops being the highest.
# v1 is pinned now so the first v2 freezes it; a version below the highest that is
# missing here is itself a failure.
PINS: dict[int, str] = {
    1: "62e26affd38e791e6f2948360d1a5c624d64715f5514656014de68ea1b4375aa",
    2: "d3abc65d373e0be4e36d50b4f23c727b5768430f9c810ccc955d49fa5befe3ef",
}


def _hash(version: int) -> str:
    data = (resources.files("meridian.domain.docmodel") / f"v{version}.yaml").read_bytes()
    return hashlib.sha256(data).hexdigest()


def test_pins_cover_exactly_the_versions_below_the_highest() -> None:
    versions = available_versions()
    frozen = {v for v in versions if v < max(versions)}
    # PINS may also hold versions not yet frozen (the current highest): v1 is pinned early.
    assert frozen <= set(PINS), f"unpinned frozen versions: {sorted(frozen - set(PINS))}"
    assert set(PINS) <= set(versions), "a pin names a version that is not shipped"


def test_frozen_versions_are_unchanged() -> None:
    versions = available_versions()
    for version in versions:
        if version == max(versions):
            continue
        assert _hash(version) == PINS[version], (
            f"v{version}.yaml is frozen (a newer version exists) but its content changed; "
            f"add v{version + 1}.yaml instead of editing a frozen file"
        )


def test_the_pin_for_v1_is_its_current_hash() -> None:
    # Permanent: PINS[1] must always equal the file on disk.
    assert PINS[1] == _hash(1), (
        f"v1.yaml no longer matches its pin. If a v2 or later exists, v1 is frozen: add a "
        f"new version instead of updating the pin. While v1 is the highest, an edit to "
        f"v1.yaml requires updating PINS[1] to {_hash(1)}."
    )


def test_every_pin_is_its_versions_current_hash() -> None:
    # A pinned version is guarded from the moment it is pinned, the highest included, so
    # an edit to a merged v2.yaml fails here before a v3 exists to freeze it.
    for version, pin in PINS.items():
        assert pin == _hash(version), (
            f"v{version}.yaml no longer matches its pin; a merged version is never edited: "
            f"add v{max(PINS) + 1}.yaml instead"
        )
