import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentscope.core import compute_cost_usd


def test_local_model_is_always_free() -> None:
    assert compute_cost_usd(1_000_000, 1_000_000, 0.0, 0.0) == 0.0


def test_known_price() -> None:
    # 1M in @ $0.50 + 2M out @ $1.50 = $3.50
    assert compute_cost_usd(1_000_000, 2_000_000, 0.50, 1.50) == pytest.approx(3.50)


def test_small_call_precision() -> None:
    # 1,234 in @ $0.10/M + 567 out @ $0.40/M
    expected = (1234 * 0.10 + 567 * 0.40) / 1_000_000
    assert compute_cost_usd(1234, 567, 0.10, 0.40) == pytest.approx(expected)


@pytest.mark.parametrize(
    ("inp", "out", "pin", "pout"),
    [(-1, 0, 0, 0), (0, -1, 0, 0), (0, 0, -0.1, 0), (0, 0, 0, -0.1)],
)
def test_negative_inputs_rejected(inp: int, out: int, pin: float, pout: float) -> None:
    with pytest.raises(ValueError):
        compute_cost_usd(inp, out, pin, pout)


@given(
    st.integers(0, 10_000_000),
    st.integers(0, 10_000_000),
    st.floats(0, 100, allow_nan=False),
    st.floats(0, 100, allow_nan=False),
)
def test_cost_is_non_negative_and_monotonic(inp: int, out: int, pin: float, pout: float) -> None:
    base = compute_cost_usd(inp, out, pin, pout)
    assert base >= 0
    assert compute_cost_usd(inp + 1, out, pin, pout) >= base
    assert compute_cost_usd(inp, out + 1, pin, pout) >= base
