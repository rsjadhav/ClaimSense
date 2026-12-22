import pytest

from api.app.main import _percentile


@pytest.mark.parametrize(
    ("values", "percentile", "expected"),
    [
        ([], 0.50, 0),
        ([2229], 0.50, 2229),
        ([10, 20, 30, 40], 0.50, 25),
        ([10, 20, 30, 40], 0.95, 38.5),
        ([10, 20, 30, 40], 1, 40),
    ],
)
def test_percentile_uses_linear_interpolation(values, percentile, expected):
    assert _percentile(values, percentile) == expected


@pytest.mark.parametrize("percentile", [-0.01, 1.01])
def test_percentile_rejects_out_of_range_values(percentile):
    with pytest.raises(ValueError, match="between 0 and 1"):
        _percentile([10, 20], percentile)
