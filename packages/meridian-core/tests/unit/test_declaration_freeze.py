"""The declaration freeze (document-model-declaration §3, owed by the storage piece).

A merged declaration version is frozen: a stored revision is read under the rules it was
written with, so a pinned `v<N>.yaml` never changes. A change is a new `v<N+1>.yaml`,
pinned when it merges.
"""

import hashlib
from importlib import resources

from meridian.application.docmodel import available_versions

# sha256 of each shipped version's bytes, recorded when the version merges. A version
# below the highest that is missing here is itself a failure.
PINS: dict[int, str] = {
    1: "62e26affd38e791e6f2948360d1a5c624d64715f5514656014de68ea1b4375aa",
    2: "d3abc65d373e0be4e36d50b4f23c727b5768430f9c810ccc955d49fa5befe3ef",
    3: "95464557f19a661407185477a693a023be5d41d83dfe3562031a11bb0cd19ede",
    4: "f6df5216c042ec07d9ab2e7dd1f02d47570341e9ccf9f421e67c95ad773e8935",
    5: "68c3de2a6d20741689a83843c077dacf4c17220e8d170adad5515ddf5fecce1e",
    6: "9f373e02dc228efc7a54653f6c7c69f4822d9271db178571b8c080bf0f410a51",
    7: "7d9162c4393e45dfb8b0d8fda876ee317f14e6230b4487d6f3f41655f9b3ae2e",
    8: "09312845ca9be22dd1e4eeec62e6dae16d34b630d1dfd6a49765c8bb3279e66e",
    9: "b06f49361d4a5229eee17b58bca16b6193b8eef17bb42c979dcdfb2840ccf598",
    10: "4f8e22c194094dd2f37a59b6c05b0ecfba8e2751a19e79ae14d41bdccd908478",
    11: "0ba4e3cbf7c959c0014b86183d3466fc9df7ae63a7d08d5898feb1a24a73eb77",
    12: "66703e667e2452fbc4cf58979968e4d74fa99b297debc4a85977fd5f2de844ac",
    13: "1a5a234094cbdb11f354a72b7eb008b72a25a7b8c5ec929c0c3c18bc202dbdce",
    14: "3dca55ce0d527d5b7d98457f991dcb746d463effd79ac81eafc7cc4b3d331e7d",
    15: "55964dd013f06f308e5c530e9f6ebdb1279d4ab90b80e034a0704918a37540b4",
    16: "3ab3f943bd206047bf8cacccbf0b5cab9e1e2ed5c30a256de6932b23f6a440c3",
    17: "006047111e1def60cd946eef33e1d34f44f1fb585ff3674ce290d0a6c4e18fe8",
    18: "662318cfbfe208bb639e780e37c5714ffc652a4ba915f153efc805061e189ec0",
    19: "b9a2218a00323e8d602d2aead9708f108bad7d820f6c91adc2bda6541de2e25e",
    20: "4fa715c81ccd301850bd928264aff865e4eb26aded8dde671cae6ff73db1ed58",
    21: "b067251122e830b705f4b251e7580312da1a299983a1281f1688fa712e81e668",
    22: "551ce44334581670ba1033a660742f25dfb0ac5b435df316604db3c1a74a89f0",
    23: "d0d28c4800b8f6c15c66fd06301e8be92f58facc8ae0347dbaf6f17fa0008289",
    24: "a41945d83a4fe65280c324bcc5d96f6ff7b8625d7477baf08532a1ccb57e743b",
    25: "73fc3b8112a6e54d4e70e16a7e6b61bf4c8e71a8e386e20b65321f9c72596a17",
    26: "80b87471b9a251b6dd7cb9f623df1d17d7a79fc56aa46c8e4bd8b0d0b99112b0",
    27: "524fdb8ac77a0e16aa02fe9a29d142b89e6016a4b677b67dd977a860d9d7d5a0",
    28: "4249bb1550262b3b79e8f677dd2c7938dcc672f9aefdafdc00a11d99a2e35491",
    29: "53ec23f27f3594fce4f317ff4d214c73b4f3fac67d50cb06d37713de5275c1a5",
    30: "9a86807a21f95f493d6e50717e1ec0cf4d8aac56111e01603e875ce110bb10e5",
    31: "5f3aa89f32aec61339f8146d78738eed69e177b054bbada88c37996544a0ef1c",
    32: "77c69ea73a25c3af0c78ff0abc0a74fc672d6c269c4fa2fe835722fbb525053c",
}


def _hash(version: int) -> str:
    data = (resources.files("meridian.domain.docmodel") / f"v{version}.yaml").read_bytes()
    return hashlib.sha256(data).hexdigest()


def test_pins_cover_exactly_the_versions_below_the_highest() -> None:
    versions = available_versions()
    frozen = {v for v in versions if v < max(versions)}
    # PINS also holds the current highest: every version is pinned when it merges.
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
        "v1.yaml no longer matches its pin; v1 is frozen: add a new version instead"
    )


def test_every_pin_is_its_versions_current_hash() -> None:
    # A pinned version is guarded from the moment it is pinned, the highest included, so
    # an edit to a merged v2.yaml fails here before a v3 exists to freeze it.
    for version, pin in PINS.items():
        assert pin == _hash(version), (
            f"v{version}.yaml no longer matches its pin; a merged version is never edited: "
            f"add v{max(PINS) + 1}.yaml instead"
        )
