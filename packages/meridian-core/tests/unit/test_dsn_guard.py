import pytest
from dsn_guard import require_test_dsn


def test_a_test_dsn_passes():
    assert require_test_dsn("postgresql://u:p@localhost:55432/meridian_test").endswith(
        "meridian_test"
    )


@pytest.mark.parametrize(
    "dsn",
    [
        "postgresql://localhost/meridian",
        "postgresql://localhost:5432/meridian_test_backup",
        "postgresql:///meridian",
    ],
)
def test_a_non_test_dsn_is_refused(dsn):
    with pytest.raises(RuntimeError, match="_test"):
        require_test_dsn(dsn)
